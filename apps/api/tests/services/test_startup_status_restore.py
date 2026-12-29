"""レポート一覧（report_status.json）を読めない間、空の一覧とみなして動かないことを確かめる。

本物の起動処理（main の lifespan）を、メモリ上の偽コンテナにつないで通す。
"""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from azure.core.exceptions import HttpResponseError, ServiceRequestError
from fastapi.testclient import TestClient

from src import main
from src.routers import report_reader
from src.schemas.admin_report import ReportInput
from src.services import report_launcher, report_list_gate, report_status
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
    monkeypatch.setattr(report_list_gate, "RETRY_INTERVAL_SECONDS", 0.02)
    return azure


def _start():
    return TestClient(main.app)


def _list(client, path="/admin/reports"):
    key = main.settings.ADMIN_API_KEY if path.startswith("/admin") else main.settings.PUBLIC_API_KEY
    return client.get(path, headers={"x-api-key": key})


def _wait_until_available(client):
    deadline = time.monotonic() + 5
    while _list(client).status_code == 503:
        assert time.monotonic() < deadline, "読めるようになっても 503 のまま"
        time.sleep(0.02)
    response = _list(client)
    assert response.status_code == 200
    return {report["slug"] for report in response.json()}


def _assert_unavailable(client, reason):
    """読めていないと答え、死活確認には応え、0 件や 404 とは答えない"""
    assert client.get("/").status_code == 200
    for path in ("/admin/reports", "/reports", "/reports/open"):
        response = _list(client, path)
        assert response.status_code == 503, path
        assert response.json()["detail"] == report_list_gate.MESSAGES[reason]
        assert response.headers["cache-control"] == "no-store"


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
    with _start() as client:
        assert _wait_until_available(client) == {"open", "secret-slug"}
        _complete_a_report()

    assert set(json.loads(server.container.blobs[STATUS_BLOB])) == {"open", "secret-slug", "new"}


@pytest.mark.parametrize("while_reading", [False, True])
@pytest.mark.parametrize("error", [ServiceRequestError("unreachable"), HttpResponseError("403")])
def test_unreadable_list_is_not_treated_as_empty_and_recovers_by_itself(server, error, while_reading):
    before = dict(server.container.blobs)
    with pytest.MonkeyPatch.context() as failing:
        _fail_download(failing, error, while_reading=while_reading)
        client = _start()
        client.__enter__()
        try:
            _assert_unavailable(client, "unreadable")
            assert server.container.blobs == before
            failing.undo()  # 障害が終わる
            assert _wait_until_available(client) == {"open", "secret-slug"}
            _complete_a_report()
        finally:
            client.__exit__(None, None, None)

    assert set(json.loads(server.container.blobs[STATUS_BLOB])) == {"open", "secret-slug", "new"}


@pytest.mark.parametrize("content", [b"", b'{"open": {', b"[]", b"\xff\xfe"])
def test_broken_list_is_kept_and_reports_return_once_it_is_fixed(server, content):
    server.container.blobs[STATUS_BLOB] = content
    before = dict(server.container.blobs)

    with _start() as client:
        _assert_unavailable(client, "broken")
        assert server.container.blobs == before

        server.container.blobs[STATUS_BLOB] = json.dumps(STORED).encode()
        assert _wait_until_available(client) == {"open", "secret-slug"}


def test_missing_list_with_outputs_is_not_a_new_environment(server):
    del server.container.blobs[STATUS_BLOB]

    with _start() as client:
        _assert_unavailable(client, "missing")
        assert STATUS_BLOB not in server.container.blobs

        # 失ったことを承知で空から始めるときは、運用者が {} を置く
        server.container.blobs[STATUS_BLOB] = b"{}"
        assert _wait_until_available(client) == set()


def test_unlistable_storage_is_not_a_new_environment(server):
    del server.container.blobs[STATUS_BLOB]
    server.container.list_error = HttpResponseError("403")

    with _start() as client:
        _assert_unavailable(client, "unreadable")
    assert STATUS_BLOB not in server.container.blobs


def test_new_environment_stores_an_empty_list_before_the_first_report(server):
    """最初のレポートの出力を保存した直後に落ちても、次の起動で「一覧が失われた」と扱わない"""
    server.container.blobs.clear()

    with _start() as client:
        assert _wait_until_available(client) == set()
        assert server.container.blobs == {STATUS_BLOB: b"{}"}
        server.container.blobs[RESULT_BLOB.format("first")] = b"{}"

    with _start() as client:
        assert _wait_until_available(client) == set()


def test_new_environment_that_cannot_be_written_is_unavailable(server, monkeypatch):
    server.container.blobs.clear()

    def denied(self, data, overwrite=False):
        raise HttpResponseError("403")

    monkeypatch.setattr(FakeBlobClient, "upload_blob", denied)

    with _start() as client:
        _assert_unavailable(client, "unreadable")


def test_list_created_by_another_server_is_not_overwritten(server, monkeypatch):
    """無いと確かめた直後に別の API が一覧を作っても、空の一覧で上書きしない"""
    server.container.blobs.clear()
    stored = json.dumps(STORED).encode()
    original = server.container.list_blobs

    def list_blobs(name_starts_with=None):
        result = original(name_starts_with)
        server.container.blobs.setdefault(STATUS_BLOB, stored)
        return result

    monkeypatch.setattr(server.container, "list_blobs", list_blobs)

    with _start() as client:
        assert _wait_until_available(client) == {"open", "secret-slug"}
    assert server.container.blobs[STATUS_BLOB] == stored


@pytest.mark.parametrize("prefix", ["outputs/", "configs/", "inputs/"])
def test_failure_of_other_files_does_not_block_reports(server, monkeypatch, prefix):
    """一覧以外の取得の失敗は、一覧を壊さないので 503 にしない"""
    _fail_download(monkeypatch, ServiceRequestError("unreachable"), prefix=prefix)

    with _start() as client:
        assert _wait_until_available(client) == {"open", "secret-slug"}


@pytest.mark.parametrize("storage_type", ["local", "azure_blob"])
def test_broken_local_list_is_not_overwritten(server, monkeypatch, storage_type):
    monkeypatch.setattr(main.settings, "STORAGE_TYPE", storage_type)
    report_status.STATE_FILE.parent.mkdir(parents=True)
    report_status.STATE_FILE.write_text('{"open": {', encoding="utf-8")

    with _start() as client:
        _assert_unavailable(client, "broken")

    assert report_status.STATE_FILE.read_text(encoding="utf-8") == '{"open": {'


def test_local_storage_starts_without_a_list(server, monkeypatch):
    monkeypatch.setattr(main.settings, "STORAGE_TYPE", "local")

    with _start() as client:
        assert _wait_until_available(client) == set()


def test_incomplete_storage_settings_do_not_look_like_an_empty_list(server, monkeypatch):
    monkeypatch.setattr(main.settings, "AZURE_BLOB_STORAGE_CONTAINER_NAME", None)

    with _start() as client:
        _assert_unavailable(client, "unreadable")


def test_slow_loading_does_not_block_the_health_check(server, monkeypatch):
    """読み込みが長引いても、待つ上限を過ぎたら死活確認に応える（待ち続けると再起動を繰り返す）"""
    monkeypatch.setattr(report_list_gate, "STARTUP_WAIT_SECONDS", 0.05)
    release = threading.Event()
    original = main.initialize_from_storage
    monkeypatch.setattr(main, "initialize_from_storage", lambda: release.wait(5) and original())

    with _start() as client:
        _assert_unavailable(client, "loading")
        release.set()
        assert _wait_until_available(client) == {"open", "secret-slug"}


def test_every_report_route_is_blocked(server):
    """新しい API を足したときに、503 の対象から漏れないようにする"""
    server.container.blobs[STATUS_BLOB] = b"broken"
    prefixes = ("/reports", "/admin/reports", "/admin/comments", report_reader.REPORT_READER_PATH)
    checked = 0

    with _start() as client:
        for path, operations in main.app.openapi()["paths"].items():
            if path.startswith(prefixes):
                for method in operations:
                    assert client.request(method, path.replace("{slug}", "open")).status_code == 503, (method, path)
                    checked += 1
    assert checked >= 20


def test_neither_response_nor_log_shows_the_content(server, capfd):
    server.container.blobs[STATUS_BLOB] = json.dumps(STORED).encode()[:-1]

    with _start() as client:
        text = _list(client).text

    output = "".join(capfd.readouterr())
    assert "secret-slug" not in text + output


def _restart(server, monkeypatch, name="restarted"):
    """ディスクが空の新しいサーバーで起動し直した時の、一覧を返す"""
    server.use_server(name)
    monkeypatch.setattr(report_status, "STATE_FILE", server.root / "data" / "report_status.json")
    monkeypatch.setattr(report_status, "_report_status", {})
    with _start() as client:
        _wait_until_available(client)
        return {report["slug"]: report["status"] for report in _list(client).json()}


def _reason(slug):
    path = report_launcher.settings.REPORT_DIR / slug / "hierarchical_status.json"
    return json.loads(path.read_text(encoding="utf-8"))["error"]


def _launch(monkeypatch, popen, slug="new"):
    monkeypatch.setattr(report_launcher.subprocess, "Popen", popen)
    monkeypatch.setattr(report_launcher, "_build_config", lambda _: {})
    monkeypatch.setattr(report_launcher, "save_input_file", lambda _: None)
    report_launcher.launch_report_generation(
        ReportInput.model_construct(input=slug, question="問い", intro="", is_pubcom=False)
    )


def test_failed_report_keeps_its_reason_after_a_restart(server, monkeypatch):
    with _start() as client:
        _wait_until_available(client)
        report_status.add_new_report_to_status(
            ReportInput.model_construct(input="new", question="問い", intro="", is_pubcom=False)
        )
        report_launcher._monitor_process(SimpleNamespace(wait=lambda: 137), "new")

    assert _restart(server, monkeypatch)["new"] == "error"
    assert _reason("new") == report_launcher.SIGKILL_ERROR


def test_report_that_could_not_start_stays_in_the_list_after_a_restart(server, monkeypatch):
    def popen(*args, **kwargs):
        raise OSError("cannot start")

    with _start() as client:
        _wait_until_available(client)
        with pytest.raises(OSError):
            _launch(monkeypatch, popen)

    assert _restart(server, monkeypatch)["new"] == "error"
    assert "cannot start" in _reason("new")


def test_report_interrupted_by_a_restart_stays_in_the_list(server, monkeypatch):
    """分析の途中で API が止まっても、一覧から消えず、再起動で中断されたと分かる"""
    never_finished = threading.Event()
    with _start() as client:
        _wait_until_available(client)
        monkeypatch.setattr(report_launcher, "_monitor_process", lambda *args: never_finished.wait(5))
        _launch(monkeypatch, lambda *args, **kwargs: SimpleNamespace())

    assert _restart(server, monkeypatch)["new"] == "error"
    assert _reason("new") == report_launcher.INTERRUPTED_ERROR
    never_finished.set()
    # 2 回目の再起動でも、理由が残っている
    assert _restart(server, monkeypatch, "restarted-again")["new"] == "error"
    assert _reason("new") == report_launcher.INTERRUPTED_ERROR


def test_storage_failure_does_not_stop_the_launch_or_hide_the_reason(server, monkeypatch):
    with _start() as client:
        _wait_until_available(client)

        def upload_blob(self, data, overwrite=False):
            raise ServiceRequestError("unreachable")

        monkeypatch.setattr(FakeBlobClient, "upload_blob", upload_blob)
        monkeypatch.setattr(report_launcher, "_monitor_process", lambda *args: None)
        _launch(monkeypatch, lambda *args, **kwargs: SimpleNamespace())
        report_launcher._settle_failed_report("new", "boom")

    assert report_status.get_status("new") == "error"
    assert _reason("new") == "boom"
