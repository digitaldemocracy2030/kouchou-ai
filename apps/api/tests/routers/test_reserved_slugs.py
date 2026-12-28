"""公開ビューアのページや静的サイトの出力と重なる ID で、レポートを作れないことのテスト"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import admin_report
from src.schemas.report import ReportStatus
from src.services import report_duplicate
from src.utils.slug_utils import RESERVED_SLUGS, validate_slug

VIEWER = Path(__file__).resolve().parents[4] / "apps" / "public-viewer"
BODY = {
    "question": "Q",
    "intro": "I",
    "cluster": [2, 4],
    "model": "gpt-5.6-luna",
    "workers": 1,
    "prompt": {"extraction": "e", "initial_labelling": "i", "merge_labelling": "m", "overview": "o"},
    "comments": [],
    "is_pubcom": False,
    "inputType": "file",
    "is_embedded_at_local": False,
    "local_llm_address": None,
}


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(admin_report.router)
    app.dependency_overrides[admin_report.verify_admin_api_key] = lambda: "ok"
    return TestClient(app)


@pytest.mark.parametrize(("slug", "status"), [("faq", 400), ("FAQ", 400), ("data", 400), ("faq-2026", 200)])
def test_create_rejects_reserved_ids(client, monkeypatch, slug, status):
    launch = MagicMock()
    monkeypatch.setattr(admin_report, "launch_report_generation", launch)
    monkeypatch.setattr(admin_report, "slug_exists_anywhere", lambda *args, **kwargs: False)

    response = client.post("/admin/reports", json={**BODY, "input": slug})

    assert response.status_code == status, response.text
    assert launch.called == (status == 200)
    if status == 400:
        assert slug in response.json()["detail"]


def test_duplicate_rejects_reserved_ids(client, monkeypatch):
    source = MagicMock(slug="source", status=ReportStatus.READY)
    lock = MagicMock()
    monkeypatch.setattr(admin_report, "load_status_as_reports", lambda **kwargs: [source])
    monkeypatch.setattr(report_duplicate, "acquire_duplicate_lock", lock)

    response = client.post("/admin/reports/source/duplicate", json={"newSlug": "images"})

    assert response.status_code == 400
    assert "images" in response.json()["detail"]
    lock.assert_not_called()


def test_existing_reports_with_reserved_ids_stay_operable():
    """予約名を決める前に作ったレポートも、削除や非公開への変更ができる"""
    for slug in RESERVED_SLUGS:
        validate_slug(slug)


@pytest.mark.skipif(not VIEWER.is_dir(), reason="API だけを取り出した環境では public-viewer が無い")
def test_viewer_pages_and_public_directories_are_reserved():
    """公開ビューアにページや共通ファイルの置き場を足したら、予約名にも足す"""
    pages = {path.relative_to(VIEWER / "app").parts[0] for path in (VIEWER / "app").glob("*/**/page.tsx")}
    assets = {path.name for path in (VIEWER / "public").iterdir() if path.is_dir()}

    assert "faq" in pages
    assert (pages - {"[slug]"}) | assets <= RESERVED_SLUGS
