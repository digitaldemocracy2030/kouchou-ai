import json
from pathlib import Path

import openai

try:  # pragma: no cover - optional dependency
    from google.genai import errors as genai_errors
except Exception:  # pragma: no cover
    genai_errors = None

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Security
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, ORJSONResponse, Response
from fastapi.security.api_key import APIKeyHeader

from src.config import settings
from src.core.exceptions import (
    ClusterCSVParseError,
    ClusterFileNotFound,
    ClusterNotFound,
    ConfigFileNotFound,
    ConfigJSONParseError,
)
from src.repositories.cluster_repository import ClusterRepository
from src.repositories.config_repository import ConfigRepository
from src.schemas.admin_report import ReportDuplicateRequest, ReportInput, ReportVisibilityUpdate
from src.schemas.cluster import ClusterResponse, ClusterUpdate
from src.schemas.report import Report, ReportStatus
from src.schemas.report_config import ReportConfigUpdate
from src.schemas.visualization_config import ReportDisplayConfig, parse_saved_visualization_config
from src.services.analysis_config import preserve_llm_grouping_sample_size, prune_config_for_mode
from src.services.llm_models import get_models_by_provider
from src.services.llm_pricing import LLMPricing
from src.services.report_duplicate import duplicate_report, slug_exists_anywhere
from src.services.report_launcher import execute_aggregation, launch_report_generation
from src.services.report_ponchie import generate_ponchie_png, load_ponchie_prompt
from src.services.report_status import (
    add_analysis_data,
    invalidate_report_cache,
    load_status_as_reports,
    mark_report_deleted,
    update_report_config,
    update_report_visibility_state,
)
from src.services.report_sync import ReportSyncService
from src.utils.logger import setup_logger
from src.utils.slug_utils import reject_reserved_slug, validate_slug

slogger = setup_logger()
router = APIRouter()
MAX_ERROR_LOG_CHARS = 4000

api_key_header = APIKeyHeader(name="x-api-key", auto_error=False)


async def verify_admin_api_key(api_key: str = Security(api_key_header)):
    if not api_key or api_key != settings.ADMIN_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return api_key


def validate_path_within_report_dir(path) -> None:
    """Validate that resolved path is within REPORT_DIR.

    Args:
        path: The path to validate

    Raises:
        HTTPException: If path escapes REPORT_DIR
    """
    try:
        resolved = path.resolve()
        report_dir_resolved = settings.REPORT_DIR.resolve()
        if not str(resolved).startswith(str(report_dir_resolved)):
            raise HTTPException(status_code=400, detail="Invalid path")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path") from None


def _ensure_report_editable(slug: str) -> None:
    """編集（タイトル・説明、意見グループ名）で再集計を起動してよいレポートかを確かめる

    削除済みのレポートを編集すると、再集計の完了時に status が ready に戻り、削除前の
    公開状態のまま復活する。生成中のレポートを編集すると、生成より先に終わった再集計が
    ready にしてしまう。どちらも再集計を起動する前に拒否する。
    status に無い slug は従来どおり扱う（後段の設定ファイル・CSV の読み込みで判定される）。
    """
    report = next((r for r in load_status_as_reports(include_deleted=True) if r.slug == slug), None)
    if report is None:
        return
    if report.status == ReportStatus.DELETED:
        raise HTTPException(status_code=404, detail=f"Report {slug} not found")
    if report.status == ReportStatus.PROCESSING:
        raise HTTPException(status_code=409, detail=f"Report {slug} is still being generated")


@router.get("/admin/reports")
async def get_reports(api_key: str = Depends(verify_admin_api_key)) -> list[Report]:
    return list(map(add_analysis_data, load_status_as_reports()))


@router.post("/admin/reports", status_code=202)
async def create_report(
    report: ReportInput, request: Request, api_key: str = Depends(verify_admin_api_key)
) -> ORJSONResponse:
    # report.input はファイル名・パス構成要素として使われるため、
    # 他エンドポイント同様に slug 検証でパストラバーサルを防ぐ。
    # try の外で検証し、HTTPException(400) が下の except Exception に
    # 握りつぶされて 500 になるのを避ける。
    validate_slug(report.input)
    reject_reserved_slug(report.input)
    # 既存（削除済みを含む）の slug や成果物が残る slug で作成すると、旧レポートの status・
    # 成果物を黙って上書き・再利用してしまうため、作成前に拒否する。
    # inputs/<slug>.csv は作成画面のスプレッドシート・プラグイン取り込みが作成前に書き出し、
    # launch_report_generation が report.comments から書き直すため、衝突として扱わない。
    if slug_exists_anywhere(report.input, include_input=False):
        raise HTTPException(status_code=409, detail="Report ID already exists")
    try:
        user_api_key = request.headers.get("x-user-api-key")
        launch_report_generation(report, user_api_key)
        return ORJSONResponse(
            content=None,
            headers={
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
            },
        )
    except ValueError as e:
        slogger.error(f"ValueError: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.post("/admin/reports/{slug}/duplicate", status_code=202)
async def duplicate_report_endpoint(
    slug: str,
    payload: ReportDuplicateRequest,
    request: Request,
    api_key: str = Depends(verify_admin_api_key),
) -> ORJSONResponse:
    try:
        validate_slug(slug)
        if payload.new_slug and payload.new_slug.strip():
            validate_slug(payload.new_slug)

        # source status check
        reports = load_status_as_reports(include_deleted=True)
        source_report = next((r for r in reports if r.slug == slug), None)
        if source_report is None:
            raise HTTPException(status_code=404, detail="Source report not found")
        if source_report.status == ReportStatus.DELETED:
            raise HTTPException(status_code=409, detail="Source report is deleted")
        if source_report.status not in (ReportStatus.READY, ReportStatus.ERROR):
            raise HTTPException(status_code=409, detail="Source report is not duplicatable")

        user_api_key = request.headers.get("x-user-api-key")
        new_slug = duplicate_report(slug, payload, user_api_key)

        return ORJSONResponse(
            content={
                "success": True,
                "report": {
                    "slug": new_slug,
                    "status": "processing",
                },
            },
            headers={
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
            },
        )
    except HTTPException:
        raise
    except ValueError as e:
        slogger.error(f"ValueError: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/admin/comments/{slug}/csv")
async def download_comments_csv(slug: str, api_key: str = Depends(verify_admin_api_key)) -> FileResponse:
    validate_slug(slug)
    csv_path = settings.REPORT_DIR / slug / "final_result_with_comments.csv"
    validate_path_within_report_dir(csv_path)
    if not csv_path.exists():
        raise HTTPException(status_code=404, detail="CSV file not found")
    return FileResponse(path=str(csv_path), media_type="text/csv", filename=f"kouchou_{slug}.csv")


@router.get("/admin/reports/{slug}/json")
async def download_report_json(slug: str, api_key: str = Depends(verify_admin_api_key)) -> FileResponse:
    validate_slug(slug)
    json_path = settings.REPORT_DIR / slug / "hierarchical_result.json"
    validate_path_within_report_dir(json_path)
    if not json_path.exists():
        raise HTTPException(status_code=404, detail="JSON file not found")
    return FileResponse(path=str(json_path), media_type="application/json", filename=f"kouchou_{slug}.json")


@router.post("/admin/reports/{slug}/ponchie", dependencies=[Depends(verify_admin_api_key)])
async def create_report_ponchie(slug: str) -> Response:
    validate_slug(slug)
    report = next((report for report in load_status_as_reports() if report.slug == slug), None)
    if report is None or report.status != ReportStatus.READY:
        raise HTTPException(status_code=404, detail="完了したレポートが見つかりません。")
    model = (settings.REPORT_IMAGE_MODEL or "").strip()
    if not model or not settings.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="画像生成にはサーバの OpenAI キーと画像モデルの設定が必要です。")

    result_path = (settings.REPORT_DIR / slug / "hierarchical_result.json").resolve()
    if not result_path.is_relative_to(settings.REPORT_DIR.resolve()):
        raise HTTPException(status_code=404, detail="分析結果が見つかりません。")
    try:
        prompt = await run_in_threadpool(load_ponchie_prompt, result_path)
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=422, detail="分析結果から画像用の論点を読み取れませんでした。") from error
    try:
        image = await generate_ponchie_png(prompt, settings.OPENAI_API_KEY, model)
    except (openai.OpenAIError, ValueError) as error:
        raise HTTPException(
            status_code=502, detail="ポンチ絵を生成できませんでした。画像生成の設定を確認してください。"
        ) from error
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})


def _read_error_log_excerpt(log_path: Path) -> str | None:
    if not log_path.exists():
        return None
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace").strip()
    except Exception:
        return None
    if not content:
        return None
    if len(content) <= MAX_ERROR_LOG_CHARS:
        return content
    return content[-MAX_ERROR_LOG_CHARS:]


# 管理画面に返すプロバイダーのエラー詳細の上限（長い応答本文をそのまま返さない）
MAX_PROVIDER_ERROR_DETAIL_CHARS = 300


def _api_key_verification_error_response(message: str, error_type: str, error_detail: str | None = None) -> dict:
    return {
        "success": False,
        "message": message,
        "error_detail": error_detail,
        "error_type": error_type,
    }


def _provider_error_detail(exc: BaseException, user_api_key: str | None) -> str | None:
    """外部 API（プロバイダー）の応答から、管理画面に出せる範囲のエラー情報を取り出す。

    使うのは HTTP ステータス・応答本文のエラーコード・メッセージだけ。SDK が組み立てた例外メッセージや
    リクエスト先 URL・内部例外のメッセージは使わない（接続先やスタックトレースを返さないため）。
    秘密情報らしい部分は伏せ字にし、長すぎる本文は切り詰める。取り出せるものがなければ None。
    """
    from analysis_core.services.error_summary import redact_secrets

    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        body = exc.body if isinstance(exc.body, dict) else {}
        code = body.get("code")
        message = body.get("message")
    elif genai_errors is not None and isinstance(exc, genai_errors.APIError):
        status = exc.code
        code = exc.status
        message = exc.message
    else:
        return None

    parts = []
    if isinstance(status, int):
        parts.append(f"HTTP {status}")
    if isinstance(code, str | int) and str(code).strip() and str(code) != str(status):
        parts.append(str(code).strip())
    detail = " ".join(parts)
    if isinstance(message, str) and message.strip():
        message = " ".join(message.split())
        detail = f"{detail}: {message}" if detail else message
    if not detail:
        return None
    detail = redact_secrets(detail, (user_api_key,))
    if len(detail) > MAX_PROVIDER_ERROR_DETAIL_CHARS:
        detail = detail[:MAX_PROVIDER_ERROR_DETAIL_CHARS] + "..."
    return detail


def _planned_steps(plan: object) -> list[str] | None:
    """status の plan から、今回の実行で走る工程名を順に返す（分析方式ごとに工程が違うため）。

    plan が無い・壊れている古い status では None を返し、管理画面の既定の工程表示に任せる。
    """
    if not isinstance(plan, list):
        return None
    steps = [
        item["step"]
        for item in plan
        if isinstance(item, dict) and isinstance(item.get("step"), str) and item.get("run", True)
    ]
    return steps or None


@router.get("/admin/reports/{slug}/status/step-json", dependencies=[Depends(verify_admin_api_key)])
async def get_current_step(slug: str) -> dict:
    validate_slug(slug)
    status_file = settings.REPORT_DIR / slug / "hierarchical_status.json"
    try:
        # ステータスファイルが存在しない場合は "loading" を返す
        if not status_file.exists():
            return {"current_step": "loading"}

        try:
            with open(status_file, encoding="utf-8") as f:
                status = json.load(f)
        except json.JSONDecodeError:
            # 書き込み途中のファイルを読んだ可能性があるため、失敗扱いにせず次回のポーリングに任せる
            return {"current_step": "loading", "status": "running"}

        response = {
            "status": status.get("status", "running"),
            "current_step": status.get("current_job", "loading"),
            "steps": _planned_steps(status.get("plan")),
            "token_usage": status.get("total_token_usage", 0),
            "token_usage_input": status.get("token_usage_input", 0),
            "token_usage_output": status.get("token_usage_output", 0),
            "estimated_cost": status.get("estimated_cost"),
            "provider": status.get("provider"),
            "model": status.get("model"),
            "error_message": status.get("error"),
            "error_log_path": status.get("error_log_path"),
            "error_log_excerpt": status.get("error_log_excerpt"),
        }

        if response["status"] == "error" and not response["error_log_excerpt"] and response["error_log_path"]:
            log_filename = Path(str(response["error_log_path"])).name
            log_path = settings.REPORT_DIR / slug / log_filename
            validate_path_within_report_dir(log_path)
            response["error_log_excerpt"] = _read_error_log_excerpt(log_path)

        # 全体のステータスが "completed" なら、current_step も "completed" とする
        if status.get("status") == "completed":
            response["current_step"] = "completed"
            return response

        # current_job が空文字列の場合も "loading" とする
        if not status.get("current_job"):
            response["current_step"] = "loading"
            return response

        # 有効な current_job を返す
        response["current_step"] = status.get("current_job", "unknown")
        return response
    except Exception as e:
        slogger.error(f"Error in get_current_step: {e}")
        return {
            "current_step": "error",
            "status": "error",
            "token_usage": 0,
            "token_usage_input": 0,
            "token_usage_output": 0,
            "estimated_cost": None,
            "provider": None,
            "model": None,
            "error_message": None,
            "error_log_path": None,
            "error_log_excerpt": None,
        }


@router.delete("/admin/reports/{slug}")
async def delete_report(slug: str, api_key: str = Depends(verify_admin_api_key)) -> ORJSONResponse:
    validate_slug(slug)
    try:
        # ストレージへの同期と public-viewer のキャッシュ破棄（revalidate の HTTP 呼び出し）を
        # 含むため、イベントループを塞がないよう threadpool で実行する
        await run_in_threadpool(mark_report_deleted, slug)
        return ORJSONResponse(
            content={"message": f"Report {slug} marked as deleted"},
            headers={
                "Content-Type": "application/json",
                "Access-Control-Allow-Origin": "*",
            },
        )
    except ConfigFileNotFound as e:
        slogger.error(f"ConfigFileNotFound: {e}", exc_info=True)
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ConfigJSONParseError as e:
        slogger.error(f"ConfigJSONParseError: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.patch("/admin/reports/{slug}/visibility")
async def update_report_visibility(
    slug: str, visibility_update: ReportVisibilityUpdate, api_key: str = Depends(verify_admin_api_key)
) -> dict:
    validate_slug(slug)
    try:
        # Next.js revalidate の同期 HTTP 呼び出しを含むため、イベントループを塞がないよう threadpool で実行する
        visibility = await run_in_threadpool(update_report_visibility_state, slug, visibility_update.visibility)

        return {"success": True, "visibility": visibility}
    except ValueError as e:
        slogger.error(f"ValueError: {e}", exc_info=True)
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ConfigFileNotFound as e:
        slogger.error(f"ConfigFileNotFound: {e}", exc_info=True)
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ConfigJSONParseError as e:
        slogger.error(f"ConfigJSONParseError: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.patch("/admin/reports/{slug}/config")
async def update_report_config_endpoint(
    slug: str, config: ReportConfigUpdate, api_key: str = Depends(verify_admin_api_key)
) -> dict:
    """レポートのメタデータ（タイトル、説明）を更新するエンドポイント

    Args:
        slug: レポートのスラッグ
        config: 更新するレポートの設定
        api_key: 管理者APIキー

    Returns:
        更新後のレポート情報
    """
    validate_slug(slug)
    _ensure_report_editable(slug)
    try:
        # 中間ファイル（config.json）を更新
        config_repo = ConfigRepository(slug)
        is_updated = config_repo.update_json(config)
        if not is_updated:
            raise Exception(f"Failed to update config json for {slug}")

        is_aggregation_executed = execute_aggregation(slug)
        if not is_aggregation_executed:
            raise Exception(f"Failed to execute aggregation for {slug}")

        # report_status.json を更新
        # Next.js revalidate の同期 HTTP 呼び出しを含むため threadpool で実行する
        updated_report = await run_in_threadpool(
            update_report_config,
            slug=slug,
            updated_config=config,
        )
        return {
            "success": True,
            "report": updated_report,
        }
    except ValueError as e:
        slogger.error(f"ValueError: {e}", exc_info=True)
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/admin/reports/{slug}/config")
async def get_report_config_endpoint(slug: str, api_key: str = Depends(verify_admin_api_key)) -> dict:
    """レポートの設定(config.json)を取得するエンドポイント"""
    validate_slug(slug)
    try:
        config_repo = ConfigRepository(slug)
        config = config_repo.read_from_json()
        # analysis_mode 非該当セクション（llm_grouping:null 等）を露出させない
        return {"config": preserve_llm_grouping_sample_size(prune_config_for_mode(config.model_dump()))}
    except ConfigFileNotFound as e:
        slogger.error(f"ConfigFileNotFound: {e}", exc_info=True)
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ConfigJSONParseError as e:
        slogger.error(f"ConfigJSONParseError: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/admin/reports/{slug}/cluster-labels")
async def get_clusters(slug: str, api_key: str = Depends(verify_admin_api_key)) -> dict[str, list[ClusterResponse]]:
    validate_slug(slug)
    try:
        repo = ClusterRepository(slug)
        return {
            "clusters": repo.read_from_csv(),
        }
    # FIXME: エラーハンドリングが肥大化してきた段階で、ハンドリング処理をhandler/middlewareに切り出す
    except ClusterFileNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ClusterCSVParseError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.patch("/admin/reports/{slug}/cluster-label")
async def update_cluster_label(
    slug: str, updated_cluster: ClusterUpdate, api_key: str = Depends(verify_admin_api_key)
) -> dict[str, bool]:
    validate_slug(slug)
    # FIXME: error handlingを共通化するタイミングで、error handlingを切り出す
    # issue: https://github.com/digitaldemocracy2030/kouchou-ai/issues/546
    _ensure_report_editable(slug)
    repo = ClusterRepository(slug)
    try:
        is_csv_updated = repo.update_csv(updated_cluster)
    except ClusterNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    if not is_csv_updated:
        raise HTTPException(status_code=500, detail="意見グループの更新に失敗しました")

    # aggregation を実行
    is_aggregation_executed = execute_aggregation(slug)
    if not is_aggregation_executed:
        raise HTTPException(status_code=500, detail="意見グループ更新の集計に失敗しました")

    await run_in_threadpool(invalidate_report_cache, slug)

    return {"success": True}


@router.get("/admin/reports/{slug}/visualization-config")
async def get_visualization_config(slug: str, api_key: str = Depends(verify_admin_api_key)) -> dict:
    """レポートの可視化設定を取得するエンドポイント

    Args:
        slug: レポートのスラッグ
        api_key: 管理者APIキー

    Returns:
        可視化設定
    """
    validate_slug(slug)
    visualization_config_path = settings.REPORT_DIR / slug / "visualization_config.json"
    if not visualization_config_path.exists():
        return {"visualizationConfig": None}

    try:
        with open(visualization_config_path, encoding="utf-8") as f:
            raw_config = json.load(f)
        validated_config = parse_saved_visualization_config(raw_config)
        return {"visualizationConfig": validated_config.model_dump(by_alias=True)}
    except Exception as e:
        slogger.error(f"Error reading visualization config: {e}")
        return {"visualizationConfig": None}


@router.patch("/admin/reports/{slug}/visualization-config")
async def update_visualization_config(
    slug: str, config: ReportDisplayConfig, api_key: str = Depends(verify_admin_api_key)
) -> dict:
    """レポートの可視化設定を更新するエンドポイント

    Args:
        slug: レポートのスラッグ
        config: 更新する可視化設定
        api_key: 管理者APIキー

    Returns:
        更新後の可視化設定
    """
    validate_slug(slug)
    try:
        report_dir = settings.REPORT_DIR / slug
        if not report_dir.exists():
            raise HTTPException(status_code=404, detail=f"Report {slug} not found")

        visualization_config_path = report_dir / "visualization_config.json"

        # snake_caseで保存（Pydanticのデフォルト）
        with open(visualization_config_path, mode="w", encoding="utf-8") as f:
            json.dump(config.model_dump(), f, ensure_ascii=False, indent=2)

        await run_in_threadpool(invalidate_report_cache, slug)

        # ストレージへ同期しないと、再起動時の復元で古い可視化設定に戻る
        synced = await run_in_threadpool(
            ReportSyncService().sync_report_file_to_storage, slug, "visualization_config.json"
        )
        if not synced:
            raise Exception(f"Failed to sync visualization config to storage for {slug}")

        return {
            "success": True,
            "visualizationConfig": config.model_dump(by_alias=True),
        }
    except HTTPException:
        raise
    except Exception as e:
        slogger.error(f"Error updating visualization config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/admin/models")
async def get_models(
    provider: str = Query(..., description="LLMプロバイダー名 (openai, azure, openrouter, gemini, local)"),
    address: str | None = Query(None, description="LocalLLM用アドレス（例: 127.0.0.1:1234）"),
    api_key: str = Depends(verify_admin_api_key),
) -> list[dict]:
    """指定されたプロバイダーのモデルリストを取得するエンドポイント

    Args:
        provider: LLMプロバイダー名（openai, azure, openrouter, gemini, local）
        address: LocalLLM用アドレス（localプロバイダーの場合のみ使用、例: 127.0.0.1:1234）
        api_key: 管理者APIキー

    Returns:
        モデルリスト（value, labelのリスト）
    """
    try:
        models = await get_models_by_provider(provider, address)
        return models
    except ValueError as e:
        slogger.error(f"ValueError: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        slogger.error(f"Exception: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e


@router.get("/admin/environment/verify")
async def verify_api_key(
    request: Request,
    provider: str = Query("openai"),
    model: str | None = Query(None, max_length=256),
    local_llm_address: str | None = Query(None, max_length=2048),
    api_key: str = Depends(verify_admin_api_key),
) -> dict:
    """Verify the API key for the specified provider by making a simple chat request."""

    from analysis_core.config import DEFAULT_CHAT_MODEL
    from analysis_core.services.llm import request_to_chat_ai

    if provider not in {"openai", "azure", "openrouter", "gemini", "local"}:
        raise HTTPException(status_code=400, detail="Unsupported provider")
    model = model.strip() if model else None
    local_llm_address = local_llm_address.strip() if local_llm_address else None
    if provider == "local" and (not model or not local_llm_address):
        raise HTTPException(status_code=400, detail="Local provider requires model and local_llm_address")
    user_api_key = request.headers.get("x-user-api-key")

    try:
        test_messages = [
            {"role": "system", "content": "This is a test message to verify API key."},
            {"role": "user", "content": "Hello"},
        ]

        model_map = {
            "openai": DEFAULT_CHAT_MODEL,
            "azure": "gpt-4o-mini",
            "openrouter": "openai/gpt-4o-mini-2024-07-18",
            "gemini": "gemini-3.5-flash-lite",
        }
        model = model or model_map.get(provider, DEFAULT_CHAT_MODEL)

        # request_to_chat_ai は同期 I/O（timeout + リトライ）なので、イベントループを塞がないよう threadpool で実行する
        response = await run_in_threadpool(
            request_to_chat_ai,
            messages=test_messages,
            model=model,
            provider=provider,
            user_api_key=user_api_key or None,
            local_llm_address=local_llm_address if provider == "local" else None,
            timeout_seconds=30,
            # Flex は最長 900 秒待つので、接続確認では使わない
            allow_flex=False,
        )

        if not isinstance(response[0], str) or not response[0].strip():
            return _api_key_verification_error_response(
                "チャットの応答が空でした。モデル設定を確認してください。", "unknown_error"
            )

        return {
            "success": True,
            "message": "チャット接続を確認しました。埋め込み・残高・レポート全体の動作は未確認です。",
            "error_detail": None,
            "error_type": None,
        }

    except openai.AuthenticationError as e:
        slogger.warning(f"Authentication error while verifying API key: {e}")
        return _api_key_verification_error_response(
            "認証エラー: APIキーが無効または期限切れです",
            "authentication_error",
        )
    except openai.RateLimitError as e:
        error_str = str(e).lower()
        if "insufficient_quota" in error_str or "quota exceeded" in error_str:
            slogger.warning(f"Insufficient quota while verifying API key: {e}")
            return _api_key_verification_error_response(
                "残高不足エラー: APIキーのデポジット残高が不足しています。残高を追加してください。",
                "insufficient_quota",
            )
        slogger.warning(f"Rate limit while verifying API key: {e}")
        return _api_key_verification_error_response(
            "レート制限エラー: APIリクエストの制限を超えました。しばらく待ってから再試行してください。",
            "rate_limit_error",
        )
    except Exception as e:
        gemini_code = (
            getattr(e, "code", None) if genai_errors is not None and isinstance(e, genai_errors.APIError) else None
        )
        if gemini_code in (401, 403) or (gemini_code == 400 and "API_KEY_INVALID" in str(e)):
            slogger.warning(f"Gemini authentication error while verifying API key: {e}")
            return _api_key_verification_error_response(
                "認証エラー: APIキーが無効または期限切れです",
                "authentication_error",
            )
        # request_to_gemini_chatcompletion は 429 のリトライを使い切ると RuntimeError を投げる
        if gemini_code == 429 or (
            provider == "gemini" and isinstance(e, RuntimeError) and "rate limit exceeded" in str(e).lower()
        ):
            slogger.warning(f"Gemini rate limit while verifying API key: {e}")
            return _api_key_verification_error_response(
                "レート制限エラー: APIリクエストの制限を超えました。しばらく待ってから再試行してください。",
                "rate_limit_error",
            )
        slogger.error(f"Unknown error while verifying API key: {e}", exc_info=True)
        # 原因が分かるよう、プロバイダーの応答（ステータス・コード・メッセージ）だけを詳細として返す
        error_detail = _provider_error_detail(e, user_api_key)
        if provider == "azure":
            return _api_key_verification_error_response(
                "Azureの接続を確認できませんでした。AZURE_CHATCOMPLETION_VERSIONにはモデルのバージョンではなく"
                "APIバージョンを設定してください。ENDPOINT・DEPLOYMENT_NAME・API_KEYも同じAzureリソースの"
                "設定か確認してください。",
                "unknown_error",
                error_detail,
            )
        return _api_key_verification_error_response(
            "エラーが発生しました: APIの設定や接続を確認してください。",
            "unknown_error",
            error_detail,
        )


@router.get("/admin/llm-pricing")
async def get_llm_pricing(api_key: str = Depends(verify_admin_api_key)) -> dict:
    """LLMの価格情報を取得するエンドポイント

    Returns:
        dict: プロバイダーとモデルごとの価格情報
    """
    try:
        return LLMPricing.pricing_table()
    except Exception as e:
        slogger.error(f"Exception in get_llm_pricing: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error") from e
