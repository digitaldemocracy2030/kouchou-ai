from fastapi import APIRouter

from src.routers import admin_report, healthcheck, meta, plugins, report, report_reader, spreadsheet, static_export

router = APIRouter()
router.include_router(
    healthcheck.router,
)
router.include_router(report.router)
router.include_router(meta.router)
router.include_router(admin_report.router)
router.include_router(static_export.router)
router.include_router(report_reader.router)
router.include_router(spreadsheet.router)
router.include_router(plugins.router)
