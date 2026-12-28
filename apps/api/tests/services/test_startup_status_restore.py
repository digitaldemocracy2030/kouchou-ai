"""起動時にレポート一覧（report_status.json）を読めないまま動き、保存先の一覧を消してしまわないことを確かめる。

本物の起動処理（main の lifespan）を、メモリ上の偽コンテナにつないで通す。
"""

import json
from types import SimpleNamespace

import pytest
from azure.core.exceptions import HttpResponseError, ServiceRequestError
from fastapi.testclient import TestClient

from src import main
from src.schemas.admin_report import ReportInput
from src.services import report_launcher, report_status
from src.services.report_sync import StatusRestoreError
from tests.services.test_storage_restore import FakeBlobClient, azure  # noqa: F401

STATUS_BLOB = "status/report_status.json"
RESULT_BLOB = "outputs/{}/hierarchical_result.json"


def _entry(slug, visibility):
    return {
        "slug": slug,
        "status": "ready",
        "title": slug,
        "description": "",
        "is_pubcom": False,
        "visibility": visibility,
        "created_at": "2026-01-01T00:00:00+00:00",
    }


STORED = {"open": _entry("open", "public"), "secret-slug": _entry("secret-slug", "private")}


@pytest.fixture
def server(azure, monkeypatch):  # noqa: F811
    """公開・非公開のレポートが 1 件ずつ保存されていて、ディスクが空の API サーバー"""
    azure.container.blobs[STATUS_BLOB] = json.dumps(STORED).encode()
    for slug in STORED:
        azure.container.blobs[RESULT_BLOB.format(slug)] = b"{}"
    monkeypatch.setattr(report_status, "STATE_FILE", azure.root / "data" / "report_status.json")
    monkeypatch.setattr(report_status, "_report_status", {})
    monkeypatch.setattr(report_launcher, "invalidate_report_cache", lambda slug: None)
    return azure


def _complete_a_report(slug="new"):
    """レポートを 1 件作り、完成時の保存（成果物と一覧）まで進める"""
    report_status.add_new_report_to_status(
        ReportInput.model_construct(input=slug, question="問い", intro="", is_pubcom=False)
    )
    path = report_launcher.settings.REPORT_DIR / slug / "hierarchical_result.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    report_launcher._finalize_completed_report(slug)


def _fail_download(monkeypatch, error, prefix=STATUS_BLOB, while_reading=False):
    original = FakeBlobClient.download_blob

    def download_blob(self):
        if not self.name.startswith(prefix):
            return original(self)
        if not while_reading:
            raise error

        def readinto(stream):
            stream.write(b'{"open"')
            raise error

        return SimpleNamespace(readinto=readinto)

    monkeypatch.setattr(FakeBlobClient, "download_blob", download_blob)


def test_reports_are_kept_after_a_normal_restart(server):
    with TestClient(main.get_app()):
        _complete_a_report()

    assert set(json.loads(server.container.blobs[STATUS_BLOB])) == {"open", "secret-slug", "new"}


@pytest.mark.parametrize("while_reading", [False, True])
@pytest.mark.parametrize("error", [ServiceRequestError("unreachable"), HttpResponseError("403")])
def test_startup_stops_when_the_list_cannot_be_read(server, monkeypatch, error, while_reading):
    before = dict(server.container.blobs)
    _fail_download(monkeypatch, error, while_reading=while_reading)

    with pytest.raises(StatusRestoreError):
        with TestClient(main.get_app()):
            _complete_a_report()

    assert server.container.blobs == before


@pytest.mark.parametrize("content", [b"", b'{"open": {', b"[]", b"\xff\xfe"])
def test_startup_stops_when_the_stored_list_is_broken(server, content):
    server.container.blobs[STATUS_BLOB] = content
    before = dict(server.container.blobs)

    with pytest.raises(StatusRestoreError):
        with TestClient(main.get_app()):
            _complete_a_report()
    assert server.container.blobs == before

    # 壊れた中身をローカルに残さず、保存先を直して再起動すれば回復する
    server.container.blobs[STATUS_BLOB] = json.dumps(STORED).encode()
    with TestClient(main.get_app()):
        assert set(report_status._report_status) == set(STORED)


def test_startup_stops_when_only_the_list_is_lost(server):
    """レポートの出力があるのに一覧が無いのは、新しい環境ではない"""
    del server.container.blobs[STATUS_BLOB]

    with pytest.raises(StatusRestoreError):
        with TestClient(main.get_app()):
            pass

    assert STATUS_BLOB not in server.container.blobs


def test_startup_stops_when_it_cannot_tell_whether_the_list_was_lost(server):
    del server.container.blobs[STATUS_BLOB]
    server.container.list_error = HttpResponseError("403")

    with pytest.raises(StatusRestoreError):
        with TestClient(main.get_app()):
            pass


def test_new_environment_starts_with_an_empty_list(server):
    server.container.blobs.clear()

    with TestClient(main.get_app()):
        _complete_a_report()

    assert set(json.loads(server.container.blobs[STATUS_BLOB])) == {"new"}


def test_operator_can_restart_from_an_explicitly_empty_list(server):
    server.container.blobs[STATUS_BLOB] = b"{}"

    with TestClient(main.get_app()):
        assert report_status._report_status == {}


@pytest.mark.parametrize("prefix", ["outputs/", "configs/", "inputs/"])
def test_startup_continues_when_other_files_cannot_be_read(server, monkeypatch, prefix):
    """一覧以外の取得の失敗は、一覧を壊さないので起動を止めない"""
    _fail_download(monkeypatch, ServiceRequestError("unreachable"), prefix=prefix)

    with TestClient(main.get_app()):
        _complete_a_report()

    assert set(json.loads(server.container.blobs[STATUS_BLOB])) == {"open", "secret-slug", "new"}


@pytest.mark.parametrize("storage_type", ["local", "azure_blob"])
def test_broken_local_list_is_not_overwritten(server, monkeypatch, storage_type):
    monkeypatch.setattr(main.settings, "STORAGE_TYPE", storage_type)
    report_status.STATE_FILE.parent.mkdir(parents=True)
    report_status.STATE_FILE.write_text('{"open": {', encoding="utf-8")

    with pytest.raises(StatusRestoreError):
        with TestClient(main.get_app()):
            pass

    assert report_status.STATE_FILE.read_text(encoding="utf-8") == '{"open": {'


def test_local_storage_starts_without_a_list(server, monkeypatch):
    monkeypatch.setattr(main.settings, "STORAGE_TYPE", "local")

    with TestClient(main.get_app()):
        assert report_status._report_status == {}


def test_error_does_not_show_the_content(server, capfd):
    server.container.blobs[STATUS_BLOB] = json.dumps(STORED).encode()[:-1]

    with pytest.raises(StatusRestoreError) as error:
        with TestClient(main.get_app()):
            pass

    assert STATUS_BLOB in str(error.value)
    assert "secret-slug" not in str(error.value) + "".join(capfd.readouterr())
