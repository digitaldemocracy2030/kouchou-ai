"""ストレージ（Azure Blob）への退避と、起動時の復元を、メモリ上の偽コンテナで通して確かめる。

ローカルが一時的なファイルシステムの運用では、ストレージに上げた中身だけが再起動後に残る。
呼び出しの有無ではなく、上がった中身と、戻ってきたファイルを見る。
"""

import json
from types import SimpleNamespace

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError

from src.services import report_sync, storage
from src.services.report_sync import ReportSyncService, initialize_from_storage


class FakeBlobClient:
    def __init__(self, blobs: dict[str, bytes], name: str):
        assert isinstance(name, str) and name, f"blob 名が不正: {name!r}"
        self.blobs, self.name = blobs, name

    def exists(self):
        return self.name in self.blobs

    def get_blob_properties(self):
        return SimpleNamespace(size=len(self.blobs[self.name]))

    def upload_blob(self, data, overwrite=False):
        if self.exists() and not overwrite:
            raise ResourceExistsError("already exists")
        content = data.read()
        assert isinstance(content, bytes)
        self.blobs[self.name] = content

    def download_blob(self):
        if not self.exists():
            raise ResourceNotFoundError("not found")
        return SimpleNamespace(readinto=lambda stream: stream.write(self.blobs[self.name]))


class FakeContainer:
    def __init__(self, name: str):
        self.container_name = name
        self.blobs: dict[str, bytes] = {}
        self.list_error: Exception | None = None

    def get_blob_client(self, name):
        return FakeBlobClient(self.blobs, name)

    def list_blobs(self, name_starts_with=None):
        if self.list_error:
            raise self.list_error
        return [SimpleNamespace(name=n) for n in sorted(self.blobs) if n.startswith(name_starts_with or "")]


@pytest.fixture
def azure(monkeypatch, tmp_path):
    """azure_blob を設定した API サーバー 1 台分（偽のコンテナと、空のローカルディレクトリ）"""
    env = SimpleNamespace(container=FakeContainer("reports-container"), connections=[], root=tmp_path / "server")

    class FakeBlobServiceClient:
        def __init__(self, account_url, credential):
            env.connections.append((account_url, credential))

        def get_container_client(self, name):
            assert name == env.container.container_name
            return env.container

    monkeypatch.setattr(storage, "BlobServiceClient", FakeBlobServiceClient)
    monkeypatch.setattr(storage, "DefaultAzureCredential", lambda: "managed-identity")
    monkeypatch.setattr(storage.settings, "STORAGE_TYPE", "azure_blob")
    monkeypatch.setattr(storage.settings, "AZURE_BLOB_STORAGE_ACCOUNT_NAME", "myaccount")
    monkeypatch.setattr(storage.settings, "AZURE_BLOB_STORAGE_CONTAINER_NAME", "reports-container")

    def use_server(name: str):
        env.root = tmp_path / name
        for attr in ("REPORT_DIR", "CONFIG_DIR", "INPUT_DIR"):
            monkeypatch.setattr(report_sync.settings, attr, env.root / attr)
        monkeypatch.setattr(ReportSyncService, "LOCAL_STATUS_FILE_PATH", env.root / "data" / "report_status.json")

    env.use_server = use_server
    use_server("server")
    return env


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _files(root):
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


def _save_everything(root, slug="demo"):
    """レポート 1 件分のファイルを書き、アップロードする"""
    _write(root / "REPORT_DIR" / slug / "hierarchical_result.json", '{"overview": "概要"}')
    _write(root / "REPORT_DIR" / slug / "args.csv", "arg-id,argument\nA1_0,意見\n")
    _write(root / "REPORT_DIR" / slug / "embeddings.pkl", "vectors")
    _write(root / "REPORT_DIR" / slug / "report.html", "<html></html>")
    _write(root / "CONFIG_DIR" / f"{slug}.json", '{"question": "問い"}')
    _write(root / "INPUT_DIR" / f"{slug}.csv", "comment-id,comment-body\n1,本文\n")
    _write(root / "data" / "report_status.json", json.dumps({slug: {"slug": slug, "status": "ready"}}))
    service = ReportSyncService()
    assert service.sync_report_files_to_storage(slug) is True
    assert service.sync_input_file_to_storage(slug) is True
    assert service.sync_config_file_to_storage(slug) is True
    assert service.sync_status_file_to_storage() is True


def test_reports_survive_a_restart_on_an_empty_disk(azure):
    _save_everything(azure.root)
    # アップロード後のローカルには、画面と再集計で使うファイルだけを残す
    assert sorted(p.name for p in (azure.root / "REPORT_DIR" / "demo").iterdir()) == [
        "args.csv",
        "embeddings.pkl",
        "hierarchical_result.json",
    ]

    azure.use_server("restarted")
    assert initialize_from_storage() is True

    # 複製でしか使わない embeddings.pkl は起動時には取らない
    assert _files(azure.root) == {
        "REPORT_DIR/demo/hierarchical_result.json": '{"overview": "概要"}',
        "REPORT_DIR/demo/args.csv": "arg-id,argument\nA1_0,意見\n",
        "CONFIG_DIR/demo.json": '{"question": "問い"}',
        "INPUT_DIR/demo.csv": "comment-id,comment-body\n1,本文\n",
        "data/report_status.json": json.dumps({"demo": {"slug": "demo", "status": "ready"}}),
    }


@pytest.mark.parametrize("missing", ["status/", "outputs/", "configs/", "inputs/"])
def test_startup_reports_failure_when_any_kind_of_file_is_missing(azure, missing):
    """4 種類のどれか 1 つでも戻せなければ、起動時の復元を成功と報告しない。戻せる分は戻す"""
    _save_everything(azure.root)
    for name in [n for n in azure.container.blobs if n.startswith(missing)]:
        del azure.container.blobs[name]

    azure.use_server("restarted")

    assert initialize_from_storage() is False
    restorable = [n for n in azure.container.blobs if not n.endswith(("embeddings.pkl", "report.html"))]
    assert len(_files(azure.root)) == len(restorable)


def test_startup_reports_failure_when_storage_cannot_be_listed(azure):
    _save_everything(azure.root)
    azure.container.list_error = ConnectionError("unreachable")
    azure.use_server("restarted")

    assert initialize_from_storage() is False


def test_missing_results_are_not_reported_as_uploaded(azure):
    """結果と一覧が無いのに成功と返すと、中身の無いレポートが ready になる。入力・設定は無くてもよい"""
    service = ReportSyncService()

    assert service.sync_report_files_to_storage("demo") is False
    assert service.sync_report_file_to_storage("demo", "visualization_config.json") is False
    assert service.sync_status_file_to_storage() is False
    assert service.sync_input_file_to_storage("demo") is True
    assert service.sync_config_file_to_storage("demo") is True
    assert azure.container.blobs == {}


def test_same_length_edit_overwrites_the_stored_file(azure):
    """ラベルを同じ長さの語に直したときも、ストレージの古い中身を上書きする（サイズ一致で飛ばさない）"""
    _save_everything(azure.root)
    _write(azure.root / "REPORT_DIR" / "demo" / "hierarchical_result.json", '{"overview": "修正"}')

    assert ReportSyncService().sync_report_files_to_storage("demo") is True

    assert azure.container.blobs["outputs/demo/hierarchical_result.json"].decode() == '{"overview": "修正"}'


def test_leftover_download_temp_files_do_not_stop_the_upload(azure):
    """ダウンロード途中の一時ファイルが混ざっていても、残りの成果物をすべて上げる"""
    report = azure.root / "REPORT_DIR" / "demo"
    for i in range(6):
        _write(report / f"{i}.json", str(i))
        _write(report / f".{i}.json.abc{storage.DOWNLOAD_TEMP_SUFFIX}", "partial")

    assert ReportSyncService().sync_report_files_to_storage("demo") is True

    assert sorted(azure.container.blobs) == [f"outputs/demo/{i}.json" for i in range(6)]


def test_download_report_artifacts_takes_only_the_requested_files_of_that_report(azure):
    """slug が前方一致する別レポートの成果物を混ぜない"""
    azure.container.blobs.update(
        {
            "outputs/demo/args.csv": b"mine",
            "outputs/demo/embeddings.pkl": b"mine-vectors",
            "outputs/demo/relations.csv": b"not requested",
            "outputs/demo-2/args.csv": b"other",
        }
    )

    assert ReportSyncService().download_report_artifacts("demo", ["args.csv", "embeddings.pkl"]) is True

    assert _files(azure.root) == {"REPORT_DIR/demo/args.csv": "mine", "REPORT_DIR/demo/embeddings.pkl": "mine-vectors"}


def test_download_report_artifacts_reports_files_that_do_not_exist(azure):
    azure.container.blobs["outputs/demo/args.csv"] = b"mine"

    assert ReportSyncService().download_report_artifacts("demo", ["embeddings.pkl"]) is False


def test_download_input_file_restores_only_that_report(azure):
    azure.container.blobs.update({"inputs/demo.csv": b"mine", "inputs/other.csv": b"other"})
    service = ReportSyncService()

    assert service.download_input_file("demo") is True
    # 既にローカルにあるディレクトリへ取り直しても失敗しない
    assert service.download_input_file("demo") is True
    assert service.download_input_file("absent") is False

    assert _files(azure.root) == {"INPUT_DIR/demo.csv": "mine"}


def test_download_input_file_returns_false_when_storage_raises(azure, monkeypatch):
    service = ReportSyncService()

    def broken(remote, local):
        raise ConnectionError("unreachable")

    monkeypatch.setattr(service.storage_service, "download_file", broken)
    assert service.download_input_file("demo") is False


@pytest.mark.parametrize(
    ("remote", "expected"), [("folder/", "folder/a.json"), ("", "a.json"), (".", "a.json"), ("x/b.json", "x/b.json")]
)
def test_upload_file_completes_the_blob_name_from_the_local_name(azure, tmp_path, remote, expected):
    _write(tmp_path / "a.json", "body")

    assert storage.get_storage_service().upload_file(str(tmp_path / "a.json"), remote) is True

    assert azure.container.blobs == {expected: b"body"}


def test_connects_to_the_configured_account(azure):
    storage.get_storage_service()

    assert azure.connections == [("https://myaccount.blob.core.windows.net", "managed-identity")]


@pytest.mark.parametrize("name", ["AZURE_BLOB_STORAGE_ACCOUNT_NAME", "AZURE_BLOB_STORAGE_CONTAINER_NAME"])
def test_incomplete_azure_settings_are_rejected(azure, monkeypatch, name):
    """片方でも欠けていたら、黙ってローカル扱いにせず起動時に気づけるようにする"""
    monkeypatch.setattr(storage.settings, name, None)

    with pytest.raises(ValueError, match=name):
        storage.get_storage_service()
    assert azure.connections == []


def test_local_storage_never_touches_azure(azure, monkeypatch):
    monkeypatch.setattr(storage.settings, "STORAGE_TYPE", "local")

    assert initialize_from_storage() is True  # レポートがまだ無い初回の起動
    _save_everything(azure.root)
    assert initialize_from_storage() is True

    assert azure.connections == []
    assert azure.container.blobs == {}
