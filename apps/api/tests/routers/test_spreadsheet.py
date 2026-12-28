from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers import spreadsheet
from src.routers.spreadsheet import router, verify_admin_api_key
from src.services import spreadsheet_service

ADMIN_KEY = "admin-test-key"


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    with patch.object(spreadsheet.settings, "INPUT_DIR", tmp_path):
        yield TestClient(app), tmp_path


@pytest.fixture
def client_with_key_check(tmp_path):
    """認証を上書きしない、管理 API キーを実際に検証するクライアント"""
    app = FastAPI()
    app.include_router(router)
    with (
        patch.object(spreadsheet.settings, "INPUT_DIR", tmp_path),
        patch.object(spreadsheet.settings, "ADMIN_API_KEY", ADMIN_KEY),
    ):
        (tmp_path / "sheet.csv").write_text("comment-id,comment\n1,private\n", encoding="utf-8")
        yield TestClient(app)


def test_get_spreadsheet_data_keeps_numeric_ids_and_leading_zeros_as_strings(client):
    """数値に見える comment-id や属性値も文字列のまま返す（id は str、先頭の 0 を保持）"""
    test_client, input_dir = client
    (input_dir / "sheet.csv").write_text("comment-id,comment,zip\n1,hello,01234\n2,world,00999\n", encoding="utf-8")

    response = test_client.get("/admin/spreadsheet/data/sheet")

    assert response.status_code == 200
    comments = response.json()["comments"]
    assert [c["id"] for c in comments] == ["1", "2"]
    assert [c["attribute_zip"] for c in comments] == ["01234", "00999"]


def test_get_spreadsheet_data_returns_source_url_and_attributes(client):
    """source・url・属性を取り違えずに返し、空欄の属性は載せない"""
    test_client, input_dir = client
    (input_dir / "sheet.csv").write_text(
        "comment-id,comment,source,url,年代,attribute_地域\n"
        "a,公園を増やす,窓口,https://example.com/a,30代,北区\n"
        "b,道路を直す,,,,南区\n",
        encoding="utf-8",
    )

    body = test_client.get("/admin/spreadsheet/data/sheet").json()

    assert body["status"] == "success"
    assert body["file_name"] == "sheet"
    assert body["total"] == 2
    assert body["comments"] == [
        {
            "id": "a",
            "comment": "公園を増やす",
            "source": "窓口",
            "url": "https://example.com/a",
            "attribute_年代": "30代",
            "attribute_地域": "北区",
        },
        {"id": "b", "comment": "道路を直す", "source": None, "url": None, "attribute_地域": "南区"},
    ]


def test_get_spreadsheet_data_numbers_comments_without_id_column(client):
    """comment-id 列が無い CSV でも、コメントごとに別の id を付ける"""
    test_client, input_dir = client
    (input_dir / "sheet.csv").write_text("comment\nfirst\nsecond\n", encoding="utf-8")

    comments = test_client.get("/admin/spreadsheet/data/sheet").json()["comments"]

    assert comments == [{"id": "id-1", "comment": "first"}, {"id": "id-2", "comment": "second"}]


def test_get_spreadsheet_data_distinguishes_missing_and_broken_files(client):
    """未取り込み（404）と、読めない CSV（500）を区別する"""
    test_client, input_dir = client
    (input_dir / "empty.csv").write_text("", encoding="utf-8")

    assert test_client.get("/admin/spreadsheet/data/absent").status_code == 404
    assert test_client.get("/admin/spreadsheet/data/empty").status_code == 500


def test_import_error_tells_user_the_reason(client):
    """スプレッドシートの URL でないときは 400 で、利用者が直せる理由を返す"""
    test_client, input_dir = client

    response = test_client.post(
        "/admin/spreadsheet/import", json={"url": "https://example.com/not-a-sheet", "file_name": "new-id"}
    )

    assert response.status_code == 400
    assert "スプレッドシートのURLではありません" in response.json()["detail"]
    assert list(input_dir.iterdir()) == []


def test_delete_input_reports_the_real_result(client):
    """既に無いファイルの削除は成功、不正な名前は 400、消せなかったときは 500 にする"""
    test_client, input_dir = client
    with patch.object(spreadsheet_service.settings, "INPUT_DIR", input_dir):
        absent = test_client.delete("/admin/inputs/already-deleted")
        assert absent.status_code == 200
        assert absent.json()["status"] == "success"

        assert test_client.delete("/admin/inputs/Not_Allowed").status_code == 400

        (input_dir / "locked.csv").write_text("comment\nx\n", encoding="utf-8")
        with patch.object(spreadsheet_service.os, "remove", side_effect=PermissionError("denied")):
            assert test_client.delete("/admin/inputs/locked").status_code == 500
        assert (input_dir / "locked.csv").exists()

        assert test_client.delete("/admin/inputs/locked").json()["status"] == "success"
        assert not (input_dir / "locked.csv").exists()


@pytest.mark.parametrize("key", [None, "", "wrong-key"])
def test_all_endpoints_require_admin_key(client_with_key_check, tmp_path, key):
    headers = {} if key is None else {"x-api-key": key}
    sheet = {"url": "https://docs.google.com/spreadsheets/d/x/edit", "file_name": "new-id"}

    with patch.object(spreadsheet, "process_spreadsheet_url") as fetch:
        responses = [
            client_with_key_check.get("/admin/spreadsheet/data/sheet", headers=headers),
            client_with_key_check.post("/admin/spreadsheet/import", headers=headers, json=sheet),
            client_with_key_check.delete("/admin/inputs/sheet", headers=headers),
        ]

    assert [r.status_code for r in responses] == [401, 401, 401]
    assert all("private" not in r.text for r in responses)
    fetch.assert_not_called()
    assert (tmp_path / "sheet.csv").exists()


def test_correct_admin_key_is_accepted(client_with_key_check):
    response = client_with_key_check.get("/admin/spreadsheet/data/sheet", headers={"x-api-key": ADMIN_KEY})

    assert response.status_code == 200
    assert response.json()["comments"][0]["comment"] == "private"
