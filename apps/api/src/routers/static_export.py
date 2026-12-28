"""レポートを静的サイトの zip として書き出す API（Node のビルドを実行しない）"""

import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import IO
from urllib.parse import quote

import orjson
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import Field
from starlette.types import Receive, Scope, Send

from src.config import settings
from src.routers import meta
from src.routers.admin_report import verify_admin_api_key
from src.routers.report import list_public_reports, load_public_report_body
from src.schemas.base import SchemaBaseModel
from src.schemas.metadata import Metadata
from src.schemas.report import PublicReport
from src.services.shell_export import SHELL_SLUG, is_public_site_url, package_shell
from src.utils.logger import setup_logger

slogger = setup_logger()
router = APIRouter()

ZIP_FILE_NAME = "kouchou-ai.zip"
CHUNK_SIZE = 1024 * 1024
# 指定されたのに書き出さなかった slug を知らせるヘッダー（slug ごとに URL エンコードし、カンマで区切る）
SKIPPED_SLUGS_HEADER = "X-Skipped-Slugs"


class StaticExportRequest(SchemaBaseModel):
    # 空なら、公開中の全レポートを書き出す
    slugs: list[str] = Field(default_factory=list)


def _shell_assets_dir() -> Path:
    assets = settings.STATIC_SHELL_ASSETS_DIR
    # 環境変数が空文字のときは Path(".") になる
    if assets is None or assets == Path():
        raise HTTPException(status_code=503, detail="STATIC_SHELL_ASSETS_DIR is not set")
    if not (assets / "index.html").is_file() or not (assets / SHELL_SLUG / "index.html").is_file():
        slogger.error(f"Static shell assets not found in {assets}")
        raise HTTPException(status_code=503, detail="STATIC_SHELL_ASSETS_DIR does not contain a shell build")
    return assets


def _select_reports(slugs: list[str]) -> list[PublicReport]:
    reports = list_public_reports()
    if slugs:
        reports = [report for report in reports if report.slug in slugs]
    if not reports:
        raise HTTPException(status_code=404, detail="No ready public reports to export")
    return reports


def _load_results(reports: list[PublicReport]) -> dict[str, dict]:
    results = {}
    for report in reports:
        try:
            body = load_public_report_body(report.slug, report.visibility)
            # 公開 API の応答（ORJSONResponse）と同じく、JSON で表せない NaN と Infinity を null にする
            results[report.slug] = orjson.loads(orjson.dumps(body))
        except Exception as e:
            # 文字コードや型の誤りなど、どんな壊れ方でも、どのレポートが原因で書き出せないのかを返す
            slogger.exception(f"Failed to load report {report.slug} for static export")
            raise HTTPException(status_code=500, detail=f"Failed to load report {report.slug}") from e
    return results


def _replace_meta_images(site: Path) -> None:
    """画面のビルド時に固定された画像を、今の設定の画像に置き換える（copy-image.mjs と同じ規則）"""
    images = {path.name: path for path in meta.DEFAULT_META_DIR.glob("*.png")}
    # 見本の reporter.png はテスト用の画像なので、書き出しに含めない
    images.pop("reporter.png", None)
    images.update({path.name: path for path in meta.CUSTOM_META_DIR.glob("*.png")})

    destination = site / "meta"
    destination.mkdir(exist_ok=True)
    for old in destination.glob("*.png"):
        old.unlink()
    for name, source in images.items():
        shutil.copyfile(source, destination / name)


def _build_zip(slugs: list[str], metadata: Metadata) -> tuple[IO[bytes], list[str]]:
    """配布物の zip を作り、先頭に戻した一時ファイルと、指定のうち書き出さなかった slug を返す。

    一時ファイルは、閉じると消える。
    """
    assets = _shell_assets_dir()
    reports = _select_reports(slugs)
    exported = {report.slug for report in reports}
    skipped = [slug for slug in dict.fromkeys(slugs) if slug not in exported]
    if metadata.reporter is None:
        raise HTTPException(status_code=409, detail="metadata.json must have a reporter to export reports")
    results = _load_results(reports)
    if not is_public_site_url(settings.NEXT_PUBLIC_SITE_URL):
        slogger.warning(
            "NEXT_PUBLIC_SITE_URL に公開先の URL が設定されていないため、書き出す HTML に OGP 画像を指定しません"
        )

    with tempfile.TemporaryDirectory(prefix="kouchou-static-export-") as temporary:
        site = Path(temporary) / "site"
        try:
            package_shell(
                assets,
                site,
                metadata.model_dump(mode="json", by_alias=True),
                [report.model_dump(mode="json", by_alias=True) for report in reports],
                results,
                site_url=settings.NEXT_PUBLIC_SITE_URL,
            )
        except ValueError as e:
            slogger.error(f"Failed to package static export: {e}")
            raise HTTPException(status_code=409, detail=str(e)) from e
        _replace_meta_images(site)

        archive = tempfile.TemporaryFile()
        try:
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as zip_file:
                for path in sorted(site.rglob("*")):
                    if path.is_file():
                        zip_file.write(path, path.relative_to(site).as_posix())
            archive.seek(0)
        except BaseException:
            archive.close()
            raise
        return archive, skipped


def _iter_chunks(archive: IO[bytes]) -> Iterator[bytes]:
    while chunk := archive.read(CHUNK_SIZE):
        yield chunk


class _ZipResponse(StreamingResponse):
    """zip を送り、送信が途中で切れたときも含めて、終わったら一時ファイルを閉じる"""

    def __init__(self, archive: IO[bytes], skipped: list[str]):
        headers = {"Content-Disposition": f"attachment; filename={ZIP_FILE_NAME}"}
        if skipped:
            headers[SKIPPED_SLUGS_HEADER] = ",".join(quote(slug, safe="") for slug in skipped)
        super().__init__(_iter_chunks(archive), media_type="application/zip", headers=headers)
        self._archive = archive

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._archive.close()


@router.post("/admin/reports/static-export", dependencies=[Depends(verify_admin_api_key)])
async def export_static_site(payload: StaticExportRequest) -> StreamingResponse:
    """公開中のレポートを、そのまま配信できる静的サイトの zip にして返す"""
    metadata = await meta.get_metadata_json()
    # 組み立てと圧縮は同期 I/O なので、ほかのリクエストを止めないよう別スレッドで行う
    archive, skipped = await run_in_threadpool(_build_zip, payload.slugs, metadata)
    return _ZipResponse(archive, skipped)
