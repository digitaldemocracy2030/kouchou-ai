"""scripts/test_storage.py（デプロイ前のストレージ確認）のテスト。実際のストレージには接続しない。"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from azure.core.exceptions import HttpResponseError, ResourceNotFoundError

from src.services import storage

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "test_storage.py"
STATUS_BLOB = "status/report_status.json"
PRIVATE_SLUG = "private-report-slug"


def _load():
    spec = importlib.util.spec_from_file_location("storage_health_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


health_check = _load()


class FakeContainer:
    """blob をメモリに持つ container client"""

    container_name = "testcontainer"

    def __init__(self):
        self.blobs: dict[str, bytes] = {}
        self.fail: set[tuple[str, str]] = set()  # 失敗させる (操作, パスの先頭)
        self.corrupt_uploads = False

    def _check(self, operation, path):
        if any(operation == op and path.startswith(prefix) for op, prefix in self.fail):
            raise HttpResponseError(f"{operation} failed")

    def get_blob_client(self, path):
        def upload_blob(data, overwrite):
            self._check("upload", path)
            self.blobs[path] = b"broken" if self.corrupt_uploads else data.read()

        def download_blob():
            self._check("download", path)
            if path not in self.blobs:
                raise ResourceNotFoundError("not found")
            return MagicMock(readinto=lambda file: file.write(self.blobs[path]))

        def exists():
            self._check("exists", path)
            return path in self.blobs

        return MagicMock(upload_blob=upload_blob, download_blob=download_blob, exists=exists)

    def list_blobs(self, name_starts_with):
        self._check("list", name_starts_with)
        return iter([MagicMock() for path in self.blobs if path.startswith(name_starts_with)])

    def delete_blob(self, path, delete_snapshots):
        self._check("delete", path)
        del self.blobs[path]


@pytest.fixture
def container(monkeypatch, tmp_path):
    fake = FakeContainer()
    fake.blobs[STATUS_BLOB] = json.dumps({PRIVATE_SLUG: {"title": "非公開の題名"}}).encode()
    service_client = MagicMock()
    service_client.get_container_client.return_value = fake
    monkeypatch.setattr(storage, "BlobServiceClient", MagicMock(return_value=service_client))
    monkeypatch.setattr(storage, "DefaultAzureCredential", MagicMock())
    monkeypatch.setattr(storage.settings, "STORAGE_TYPE", "azure_blob")
    monkeypatch.setattr(storage.settings, "AZURE_BLOB_STORAGE_ACCOUNT_NAME", "testaccount")
    monkeypatch.setattr(storage.settings, "AZURE_BLOB_STORAGE_CONTAINER_NAME", "testcontainer")
    # 一時ファイルの消し忘れを見るため、置き場を専用のディレクトリに向ける
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    yield fake
    assert list(temp_root.iterdir()) == []


def test_success_reads_back_status_without_showing_its_content(container, capfd):
    before = dict(container.blobs)

    assert health_check.main() == 0

    assert container.blobs == before  # 確認用の blob は残らず、report_status.json も変わらない
    output = "".join(capfd.readouterr())
    assert "report_status.json read-back successful" in output
    assert PRIVATE_SLUG not in output
    assert "非公開の題名" not in output


def test_missing_status_file_is_a_new_environment(container, capfd):
    container.blobs.clear()

    assert health_check.main() == 0

    assert "report_status.json does not exist yet" in capfd.readouterr().out
    assert container.blobs == {}


def test_missing_status_file_fails_when_report_outputs_exist(container, capfd):
    """レポートが残っているのに一覧だけが無いのは、新しい環境ではなくデータの欠落"""
    report_blob = f"outputs/{PRIVATE_SLUG}/hierarchical_result.json"
    container.blobs = {report_blob: b"{}"}

    assert health_check.main() == 1

    output = "".join(capfd.readouterr())
    assert "report_status.json is missing although report outputs exist" in output
    assert PRIVATE_SLUG not in output
    assert container.blobs == {report_blob: b"{}"}


def test_missing_status_file_fails_when_report_outputs_cannot_be_listed(container):
    container.blobs.clear()
    container.fail.add(("list", "outputs/"))

    assert health_check.main() == 1

    assert container.blobs == {}


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"", id="empty"),
        pytest.param(f'{{"{PRIVATE_SLUG}": '.encode(), id="truncated"),
        pytest.param(f'["{PRIVATE_SLUG}"]'.encode(), id="not-object"),
        pytest.param(PRIVATE_SLUG.encode() + b"\xff", id="not-utf8"),
    ],
)
def test_unreadable_status_file_fails_without_showing_its_content(container, capfd, content):
    container.blobs[STATUS_BLOB] = content

    assert health_check.main() == 1

    assert container.blobs == {STATUS_BLOB: content}
    assert PRIVATE_SLUG not in "".join(capfd.readouterr())


@pytest.mark.parametrize(
    "failure",
    [("upload", "test/"), ("download", "test/"), ("exists", STATUS_BLOB), ("download", STATUS_BLOB)],
    ids=lambda failure: "-".join(failure),
)
def test_storage_failure_fails_and_removes_the_probe(container, failure):
    container.fail.add(failure)

    assert health_check.main() == 1

    assert list(container.blobs) == [STATUS_BLOB]


def test_content_mismatch_fails(container):
    container.corrupt_uploads = True

    assert health_check.main() == 1

    assert list(container.blobs) == [STATUS_BLOB]


def test_missing_azure_settings_fail(container, monkeypatch):
    monkeypatch.setattr(storage.settings, "AZURE_BLOB_STORAGE_ACCOUNT_NAME", None)

    assert health_check.main() == 1


def test_script_exits_with_1_when_azure_storage_is_not_used(tmp_path):
    """workflow は終了コードだけを見る。ストレージを確認できていないのに 0 で終わらないこと"""
    env = {**os.environ, "STORAGE_TYPE": "local", "ADMIN_API_KEY": "dummy", "PUBLIC_API_KEY": "dummy"}

    result = subprocess.run([sys.executable, str(SCRIPT)], cwd=tmp_path, env=env, capture_output=True, text=True)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "STORAGE_TYPE=azure_blob" in result.stdout
