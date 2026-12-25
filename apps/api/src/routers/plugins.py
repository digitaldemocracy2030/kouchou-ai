"""
Plugin discovery and management API endpoints.

These endpoints allow the admin UI to:
1. Discover available input plugins
2. Check plugin configuration status
3. Validate plugin settings
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.plugins.base import PluginConfigError, PluginManifest
from src.plugins.registry import PluginRegistry, load_builtin_plugins
from src.routers.admin_report import verify_admin_api_key
from src.services.report_duplicate import ReportIdInUseError, guard_unused_report_id, slug_exists_anywhere
from src.utils.slug_utils import validate_slug

logger = logging.getLogger("uvicorn")

router = APIRouter()

# Load plugins on module import
load_builtin_plugins()


def _disabled_error(manifest: PluginManifest) -> str | None:
    """プラグインが有効になっていなければ、利用者に見せるエラー文を返す"""
    if manifest.is_enabled():
        return None
    return (
        f"入力プラグイン「{manifest.name}」は有効になっていません。"
        f"サーバーの環境変数に {manifest.get_enable_env_var()}=true を設定してください。"
    )


class PluginManifestResponse(BaseModel):
    """Response model for plugin manifest.

    PluginManifest.to_dict() と同じ項目を持つ。ここに無い項目は応答から黙って落ちるので、
    to_dict に項目を足したらここにも足す（tests/routers/test_plugins.py で照合している）。
    """

    id: str
    name: str
    description: str
    version: str
    icon: str | None
    placeholder: str
    enabledByDefault: bool
    isEnabled: bool
    isAvailable: bool
    missingSettings: list[str]
    settings: list[dict]


class PluginListResponse(BaseModel):
    """Response model for plugin list."""

    plugins: list[PluginManifestResponse]


class ValidateSourceRequest(BaseModel):
    """Request model for source validation."""

    pluginId: str
    source: str


class ValidateSourceResponse(BaseModel):
    """Response model for source validation."""

    isValid: bool
    error: str | None


@router.get("/admin/plugins", dependencies=[Depends(verify_admin_api_key)])
async def list_plugins() -> PluginListResponse:
    """
    List all registered input plugins.

    Returns all plugins with their availability status.
    Unavailable plugins will have isAvailable=false and
    missingSettings will list the required settings that are not configured.
    """
    manifests = PluginRegistry.get_all_manifests()
    return PluginListResponse(plugins=[PluginManifestResponse(**m) for m in manifests])


@router.get("/admin/plugins/{plugin_id}", dependencies=[Depends(verify_admin_api_key)])
async def get_plugin(plugin_id: str) -> PluginManifestResponse:
    """
    Get details for a specific plugin.

    Returns the plugin manifest with configuration status.
    """
    manifest = PluginRegistry.get_manifest(plugin_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"Plugin not found: {plugin_id}")
    return PluginManifestResponse(**manifest.to_dict())


@router.post("/admin/plugins/{plugin_id}/validate-source", dependencies=[Depends(verify_admin_api_key)])
async def validate_source(plugin_id: str, request: ValidateSourceRequest) -> ValidateSourceResponse:
    """
    Validate a source URL/identifier for a plugin.

    This checks if the source is valid for the given plugin
    without actually fetching any data.
    """
    plugin = PluginRegistry.get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=404, detail=f"Plugin not found: {plugin_id}")

    if disabled_error := _disabled_error(plugin.manifest):
        return ValidateSourceResponse(isValid=False, error=disabled_error)

    # Check if plugin is configured
    if not plugin.manifest.is_available():
        _, errors = plugin.manifest.validate_settings()
        return ValidateSourceResponse(isValid=False, error=f"Plugin not configured: {'; '.join(errors)}")

    is_valid, error = plugin.validate_source(request.source)
    return ValidateSourceResponse(isValid=is_valid, error=error)


DEFAULT_MAX_RESULTS = 1000


class ImportRequest(BaseModel):
    """Request model for data import."""

    source: str
    fileName: str
    maxResults: int | None = DEFAULT_MAX_RESULTS
    includeReplies: bool | None = False


class ImportResponse(BaseModel):
    """Response model for data import."""

    success: bool
    filePath: str | None
    commentCount: int
    comments: list[dict]
    error: str | None


@router.post("/admin/plugins/{plugin_id}/import", dependencies=[Depends(verify_admin_api_key)])
async def import_data(plugin_id: str, request: ImportRequest) -> ImportResponse:
    """
    Import data from a plugin source.

    Fetches data from the source and saves it as a CSV file
    in the input directory.
    """
    plugin = PluginRegistry.get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=404, detail=f"Plugin not found: {plugin_id}")

    # fileName は INPUT_DIR 配下の CSV ファイル名に使われるため、パストラバーサルを防ぐ。
    # 下の try の広い except に握りつぶされないよう、try の外で検証する。
    validate_slug(request.fileName)

    if disabled_error := _disabled_error(plugin.manifest):
        return ImportResponse(success=False, filePath=None, commentCount=0, comments=[], error=disabled_error)

    # 既存レポートの入力 CSV（inputs/<slug>.csv）を上書きさせない。
    # 作成前の取り込みで作られる inputs/<id>.csv だけの状態は、再取り込みを許すため衝突に含めない。
    if slug_exists_anywhere(request.fileName, include_input=False):
        return ImportResponse(
            success=False,
            filePath=None,
            commentCount=0,
            comments=[],
            error=str(ReportIdInUseError(request.fileName)),
        )

    try:
        # Fetch data from source
        df = plugin.fetch_data(
            request.source,
            # null は未指定と同じに扱う
            max_results=DEFAULT_MAX_RESULTS if request.maxResults is None else request.maxResults,
            include_replies=bool(request.includeReplies),
        )

        # Save to CSV
        # 取得はロックの外で行い、取得中に同じ ID でレポートが作られていないかを保存の直前に
        # 確かめる。判定から保存までをレポート作成と同じロックで囲む
        with guard_unused_report_id(request.fileName):
            file_path = plugin.save_to_csv(df, request.fileName)

        logger.info(f"Imported {len(df)} comments from {plugin_id} to {file_path}")

        return ImportResponse(
            success=True,
            filePath=str(file_path),
            commentCount=len(df),
            comments=df.to_dicts(),
            error=None,
        )

    except ReportIdInUseError as e:
        return ImportResponse(
            success=False,
            filePath=None,
            commentCount=0,
            comments=[],
            error=str(e),
        )
    except PluginConfigError as e:
        logger.error(f"Plugin configuration error: {e}")
        return ImportResponse(
            success=False,
            filePath=None,
            commentCount=0,
            comments=[],
            error=str(e),
        )
    except ValueError as e:
        logger.error(f"Import error: {e}")
        return ImportResponse(
            success=False,
            filePath=None,
            commentCount=0,
            comments=[],
            error=str(e),
        )
    except Exception as e:
        logger.exception(f"Unexpected error during import: {e}")
        return ImportResponse(
            success=False,
            filePath=None,
            commentCount=0,
            comments=[],
            error=f"予期しないエラーが発生しました: {str(e)}",
        )


class PreviewRequest(BaseModel):
    """Request model for data preview."""

    source: str
    limit: int | None = 10


class PreviewResponse(BaseModel):
    """Response model for data preview."""

    success: bool
    comments: list[dict]
    totalCount: int
    error: str | None


@router.post("/admin/plugins/{plugin_id}/preview", dependencies=[Depends(verify_admin_api_key)])
async def preview_data(plugin_id: str, request: PreviewRequest) -> PreviewResponse:
    """
    Preview data from a plugin source.

    Fetches a small sample of data to show the user before importing.
    """
    plugin = PluginRegistry.get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(status_code=404, detail=f"Plugin not found: {plugin_id}")

    if disabled_error := _disabled_error(plugin.manifest):
        return PreviewResponse(success=False, comments=[], totalCount=0, error=disabled_error)

    try:
        # Fetch a small sample
        df = plugin.fetch_data(request.source, max_results=request.limit or 10)

        return PreviewResponse(
            success=True,
            comments=df.head(request.limit or 10).to_dicts(),
            totalCount=len(df),
            error=None,
        )

    except PluginConfigError as e:
        return PreviewResponse(success=False, comments=[], totalCount=0, error=str(e))
    except ValueError as e:
        return PreviewResponse(success=False, comments=[], totalCount=0, error=str(e))
    except Exception as e:
        logger.exception(f"Unexpected error during preview: {e}")
        return PreviewResponse(
            success=False,
            comments=[],
            totalCount=0,
            error=f"予期しないエラーが発生しました: {str(e)}",
        )
