from fastapi import APIRouter, Depends

from src.routers import admin_report, healthcheck, meta, plugins, report, report_reader, spreadsheet, static_export
from src.services.report_list_gate import require_report_list

router = APIRouter()
# レポートの一覧を読み書きする router には必ず付ける（一覧を読めていない間は 503）
needs_report_list = [Depends(require_report_list)]
router.include_router(
    healthcheck.router,
)
router.include_router(report.router, dependencies=needs_report_list)
router.include_router(meta.router)
router.include_router(admin_report.router, dependencies=needs_report_list)
router.include_router(static_export.router, dependencies=needs_report_list)
router.include_router(report_reader.router, dependencies=needs_report_list)
router.include_router(spreadsheet.router)
router.include_router(plugins.router)
