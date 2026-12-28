import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import polars as pl
import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.routers.spreadsheet import router, verify_admin_api_key
from src.services import report_duplicate, spreadsheet_service


def _csv_response(text: str) -> MagicMock:
    response = MagicMock()
    response.text = text
    response.raise_for_status.return_value = None
    return response


class TestFetchPublicSpreadsheet:
    def test_requests_get_has_timeout(self):
        """timeout 未指定だと応答しないサーバーに無期限ブロックされるため、必ず timeout を渡す"""
        with patch.object(
            spreadsheet_service.requests, "get", return_value=_csv_response("comment\nhello\n")
        ) as mock_get:
            df = spreadsheet_service.fetch_public_spreadsheet("sheet-id")

        assert df["comment"].to_list() == ["hello"]
        timeout = mock_get.call_args.kwargs.get("timeout")
        assert timeout is not None
        assert timeout == spreadsheet_service.SPREADSHEET_FETCH_TIMEOUT_SECONDS

    def test_timeout_is_reported_as_value_error(self):
        with patch.object(spreadsheet_service.requests, "get", side_effect=requests.exceptions.Timeout("slow")):
            with pytest.raises(ValueError, match="スプレッドシートの取得に失敗しました"):
                spreadsheet_service.fetch_public_spreadsheet("sheet-id")


class TestImportSpreadsheetEndpoint:
    @pytest.fixture
    def client(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[verify_admin_api_key] = lambda: "test-api-key"
        return TestClient(app)

    def test_import_runs_off_event_loop(self, client, tmp_path):
        """外部 HTTP 取得を含む同期処理がイベントループ上で直接実行されないこと"""
        seen = {}

        def fake_process(url, file_name):
            try:
                asyncio.get_running_loop()
                seen["on_loop"] = True
            except RuntimeError:
                seen["on_loop"] = False
            return tmp_path / f"{file_name}.csv"

        with patch("src.routers.spreadsheet.process_spreadsheet_url", side_effect=fake_process):
            response = client.post(
                "/admin/spreadsheet/import",
                json={"url": "https://docs.google.com/spreadsheets/d/abc/edit", "file_name": "sample"},
            )

        assert response.status_code == 200
        assert seen == {"on_loop": False}


def test_fetch_public_spreadsheet_reads_all_columns_as_strings():
    """数値に見える comment-id や属性値も文字列として読み、先頭の 0 を保持する"""
    with patch.object(
        spreadsheet_service.requests,
        "get",
        return_value=_csv_response("comment-id,comment,zip\n1,hello,01234\n2,world,00999\n"),
    ):
        df = spreadsheet_service.fetch_public_spreadsheet("sheet-id")

    assert df.schema["comment-id"] == pl.Utf8
    assert df["comment-id"].to_list() == ["1", "2"]
    assert df["zip"].to_list() == ["01234", "00999"]


SHEET_URL = "https://docs.google.com/spreadsheets/d/Ab_c-123XYZ/edit?usp=sharing#gid=456"


@pytest.fixture
def sheet(monkeypatch, tmp_path):
    """Google の代わりに body を返す。charset の無い text/csv なので、requests の推定は UTF-8 にならない"""
    state = SimpleNamespace(body="", status=200, requests=[], input_dir=tmp_path)

    def fake_get(url, params=None, **kwargs):
        state.requests.append((url, params))
        response = requests.Response()
        response.status_code = state.status
        response._content = state.body.encode("utf-8")
        response.encoding = "ISO-8859-1"
        return response

    monkeypatch.setattr(spreadsheet_service.requests, "get", fake_get)
    monkeypatch.setattr(spreadsheet_service.settings, "INPUT_DIR", tmp_path)
    monkeypatch.setattr(report_duplicate, "slug_exists_anywhere", lambda slug, include_input=True: False)
    return state


def test_import_saves_the_selected_sheet_as_input_csv(sheet):
    """URL の gid のシートを取得し、日本語と属性列を保って保存する。comment-id が無ければ 1 から振る"""
    sheet.body = "comment-body,地域\n公園が欲しい,東\n道路を直して,西\n"

    path = spreadsheet_service.process_spreadsheet_url(SHEET_URL, "sample")

    assert sheet.requests == [
        ("https://docs.google.com/spreadsheets/d/Ab_c-123XYZ/export", {"format": "csv", "gid": "456"})
    ]
    assert path == sheet.input_dir / "sample.csv"
    assert pl.read_csv(path).to_dicts() == [
        {"地域": "東", "comment": "公園が欲しい", "comment-id": "id-1"},
        {"地域": "西", "comment": "道路を直して", "comment-id": "id-2"},
    ]


def test_import_without_gid_leaves_the_sheet_unspecified(sheet):
    sheet.body = "comment-id,comment,comment-body\n7,整形後,整形前\n"

    path = spreadsheet_service.process_spreadsheet_url("https://docs.google.com/spreadsheets/d/abc/edit", "sample")

    assert sheet.requests == [("https://docs.google.com/spreadsheets/d/abc/export", {"format": "csv"})]
    # comment と comment-body の両方があるときは comment を使う
    assert path.read_text(encoding="utf-8") == "comment-id,comment\n7,整形後\n"


def test_import_rejects_urls_that_are_not_google_spreadsheets(sheet):
    with pytest.raises(ValueError, match="有効なGoogleスプレッドシートのURLではありません"):
        spreadsheet_service.process_spreadsheet_url("https://example.com/sheet.csv?gid=1", "sample")
    assert sheet.requests == []


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [(200, "id,text\n1,本文\n", "カラムが必要です"), (404, "comment\nログインページ\n", "取得に失敗しました")],
)
def test_import_saves_nothing_when_the_sheet_is_unusable(sheet, status, body, message):
    sheet.status, sheet.body = status, body

    with pytest.raises(ValueError, match=message):
        spreadsheet_service.process_spreadsheet_url(SHEET_URL, "sample")
    assert list(sheet.input_dir.iterdir()) == []
