"""/admin/plugins のテスト（応答の項目・取り込み元の検証・取り込み・プレビュー・認証）"""

from unittest.mock import patch

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.plugins import base
from src.plugins.base import InputPlugin, PluginManifest, PluginSetting
from src.plugins.registry import PluginRegistry
from src.routers import admin_report, plugins
from src.routers.admin_report import verify_admin_api_key
from src.services import report_duplicate, report_status

PLACEHOLDER = "https://example.com/watch?v=..."


class _PlaceholderPlugin(InputPlugin):
    manifest = PluginManifest(
        id="placeholder-test",
        name="Placeholder Test",
        description="placeholder を持つテスト用プラグイン",
        placeholder=PLACEHOLDER,
    )

    def fetch_data(self, source, **options):
        return pl.DataFrame()


@pytest.fixture
def registered_plugin():
    # 他のテスト（レジストリのテスト）が clear() するので、登録状態を退避して戻す
    saved_plugins = dict(PluginRegistry._plugins)
    saved_instances = dict(PluginRegistry._instances)
    PluginRegistry.register(_PlaceholderPlugin)
    try:
        yield _PlaceholderPlugin.manifest
    finally:
        PluginRegistry._plugins.clear()
        PluginRegistry._plugins.update(saved_plugins)
        PluginRegistry._instances.clear()
        PluginRegistry._instances.update(saved_instances)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(plugins.router)

    async def override_verify_admin_api_key():
        return "test-api-key"

    app.dependency_overrides[verify_admin_api_key] = override_verify_admin_api_key
    return TestClient(app)


def _find(plugins_json: list[dict], plugin_id: str) -> dict:
    return next(p for p in plugins_json if p["id"] == plugin_id)


def test_list_plugins_includes_placeholder_and_is_enabled(client, registered_plugin):
    response = client.get("/admin/plugins")

    assert response.status_code == 200
    plugin = _find(response.json()["plugins"], registered_plugin.id)
    assert plugin["placeholder"] == PLACEHOLDER
    assert plugin["isEnabled"] is registered_plugin.is_enabled()


def test_get_plugin_includes_placeholder_and_is_enabled(client, registered_plugin):
    response = client.get(f"/admin/plugins/{registered_plugin.id}")

    assert response.status_code == 200
    plugin = response.json()
    assert plugin["placeholder"] == PLACEHOLDER
    assert plugin["isEnabled"] is registered_plugin.is_enabled()


def test_response_keys_match_manifest_to_dict(client, registered_plugin):
    """to_dict に項目を足したとき、応答モデルの更新漏れで黙って捨てられないようにする"""
    expected_keys = set(registered_plugin.to_dict().keys())

    listed = _find(client.get("/admin/plugins").json()["plugins"], registered_plugin.id)
    single = client.get(f"/admin/plugins/{registered_plugin.id}").json()

    assert set(listed.keys()) == expected_keys
    assert set(single.keys()) == expected_keys


SOURCE = "https://example.com/watch?v=abc"
ENABLE_ENV = "ENABLE_IMPORTTEST_INPUT_PLUGIN"
KEY_ENV = "IMPORTTEST_API_KEY"
IMPORT_URL = "/admin/plugins/importtest/import"
PREVIEW_URL = "/admin/plugins/importtest/preview"
VALIDATE_URL = "/admin/plugins/importtest/validate-source"


class _ImportPlugin(InputPlugin):
    """受け取った引数を記録し、決めた件数のコメントを返すプラグイン（外部には接続しない）"""

    manifest = PluginManifest(
        id="importtest",
        name="Import Test",
        description="取り込みのテスト用プラグイン",
        settings=[PluginSetting(key=KEY_ENV, label="テスト用キー", description="テスト用")],
    )

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.error: Exception | None = None

    def validate_source(self, source):
        return (True, None) if source == SOURCE else (False, "URL の形式が違います")

    def fetch_data(self, source, **options):
        self.ensure_configured()
        self.calls.append((source, options))
        if self.error:
            raise self.error
        return pl.DataFrame(
            {"comment-id": [f"c{i}" for i in range(12)], "comment-body": [f"意見{i}" for i in range(12)]}
        )


@pytest.fixture
def import_plugin(registered_plugin, monkeypatch, tmp_path):
    monkeypatch.setenv(ENABLE_ENV, "true")
    monkeypatch.setenv(KEY_ENV, "plugin-secret")
    for name in ("inputs", "configs", "outputs"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(base.settings, "INPUT_DIR", tmp_path / "inputs")
    monkeypatch.setattr(report_duplicate.settings, "INPUT_DIR", tmp_path / "inputs")
    monkeypatch.setattr(report_duplicate.settings, "CONFIG_DIR", tmp_path / "configs")
    monkeypatch.setattr(report_duplicate.settings, "REPORT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(report_status, "STATE_FILE", tmp_path / "report_status.json")
    PluginRegistry.register(_ImportPlugin)
    return PluginRegistry.get_plugin("importtest")


def test_import_passes_options_and_saves_what_it_returns(client, import_plugin, tmp_path):
    """指定した取り込み元・上限・返信の有無で取得し、応答と同じ内容を CSV に保存する"""
    response = client.post(
        IMPORT_URL, json={"source": SOURCE, "fileName": "new-id", "maxResults": 50, "includeReplies": True}
    )

    body = response.json()
    assert (body["success"], body["commentCount"], body["error"]) == (True, 12, None)
    assert body["comments"][0] == {"comment-id": "c0", "comment-body": "意見0"}
    assert import_plugin.calls == [(SOURCE, {"max_results": 50, "include_replies": True})]
    saved = tmp_path / "inputs" / "new-id.csv"
    assert body["filePath"] == str(saved)
    assert pl.read_csv(saved).to_dicts() == body["comments"]


def test_import_can_be_repeated_before_report_is_created(client, import_plugin):
    """作成前なら、同じ ID で取り込み直せる"""
    for _ in range(2):
        assert client.post(IMPORT_URL, json={"source": SOURCE, "fileName": "new-id"}).json()["success"] is True
    # 件数・返信を指定しないときは、1000 件まで・返信なし
    assert import_plugin.calls[-1] == (SOURCE, {"max_results": 1000, "include_replies": False})


def test_import_with_null_options_uses_the_defaults(client, import_plugin):
    """null は未指定と同じに扱う（取得元のプラグインに None を渡さない）"""
    payload = {"source": SOURCE, "fileName": "new-id", "maxResults": None, "includeReplies": None}

    assert client.post(IMPORT_URL, json=payload).json()["success"] is True
    assert import_plugin.calls == [(SOURCE, {"max_results": 1000, "include_replies": False})]


def test_import_into_existing_report_explains_the_conflict(client, import_plugin, tmp_path):
    (tmp_path / "outputs" / "city-survey").mkdir()

    body = client.post(IMPORT_URL, json={"source": SOURCE, "fileName": "city-survey"}).json()

    assert (body["success"], body["commentCount"], body["comments"]) == (False, 0, [])
    assert "city-survey" in body["error"]
    assert import_plugin.calls == []


@pytest.mark.parametrize("error", [ValueError("動画が見つかりません"), RuntimeError("想定外の失敗")])
@pytest.mark.parametrize("url", [IMPORT_URL, PREVIEW_URL])
def test_fetch_failure_is_reported_and_nothing_is_saved(client, import_plugin, tmp_path, url, error):
    """取得に失敗したら、空の成功にせず、理由つきの失敗を返す"""
    import_plugin.error = error

    response = client.post(url, json={"source": SOURCE, "fileName": "new-id"})

    assert response.status_code == 200
    body = response.json()
    assert (body["success"], body["comments"]) == (False, [])
    assert body.get("commentCount", 0) == body.get("totalCount", 0) == 0
    assert str(error) in body["error"]
    assert list((tmp_path / "inputs").iterdir()) == []


@pytest.mark.parametrize("url", [IMPORT_URL, PREVIEW_URL])
def test_missing_setting_is_named_in_the_error(client, import_plugin, monkeypatch, url):
    """設定が足りないときは、どの環境変数かを返す"""
    monkeypatch.delenv(KEY_ENV)

    response = client.post(url, json={"source": SOURCE, "fileName": "new-id"})

    assert response.status_code == 200
    body = response.json()
    assert (body["success"], body["comments"]) == (False, [])
    assert body.get("commentCount", 0) == body.get("totalCount", 0) == 0
    assert KEY_ENV in body["error"]


@pytest.mark.parametrize("enabled", [None, "false"])
@pytest.mark.parametrize("url", [IMPORT_URL, PREVIEW_URL])
def test_disabled_plugin_does_not_fetch_and_explains_how_to_enable(
    client, import_plugin, monkeypatch, tmp_path, url, enabled
):
    """API キーがあっても、有効にしていないプラグインでは取得せず、有効にする方法を返す"""
    if enabled is None:
        monkeypatch.delenv(ENABLE_ENV)
    else:
        monkeypatch.setenv(ENABLE_ENV, enabled)

    response = client.post(url, json={"source": SOURCE, "fileName": "new-id"})

    assert response.status_code == 200
    body = response.json()
    assert (body["success"], body["comments"]) == (False, [])
    assert "有効になっていません" in body["error"]
    assert f"{ENABLE_ENV}=true" in body["error"]
    assert import_plugin.calls == []
    assert list((tmp_path / "inputs").iterdir()) == []


def test_validate_source_explains_that_the_plugin_is_disabled(client, import_plugin, monkeypatch):
    monkeypatch.delenv(ENABLE_ENV)

    body = client.post(VALIDATE_URL, json={"pluginId": "importtest", "source": SOURCE}).json()

    assert body["isValid"] is False
    assert f"{ENABLE_ENV}=true" in body["error"]


@pytest.mark.parametrize(("requested", "expected"), [({"limit": 3}, 3), ({}, 10), ({"limit": None}, 10)])
def test_preview_returns_only_a_sample_and_does_not_save(client, import_plugin, tmp_path, requested, expected):
    body = client.post(PREVIEW_URL, json={"source": SOURCE, **requested}).json()

    assert (body["success"], body["error"]) == (True, None)
    assert [c["comment-id"] for c in body["comments"]] == [f"c{i}" for i in range(expected)]
    assert body["totalCount"] == 12
    assert import_plugin.calls == [(SOURCE, {"max_results": expected})]
    assert list((tmp_path / "inputs").iterdir()) == []


def test_validate_source_returns_the_plugin_verdict_without_fetching(client, import_plugin):
    def validate(source):
        return client.post(VALIDATE_URL, json={"pluginId": "importtest", "source": source}).json()

    assert validate(SOURCE) == {"isValid": True, "error": None}
    assert validate("https://example.com/other") == {"isValid": False, "error": "URL の形式が違います"}
    assert import_plugin.calls == []


def test_validate_source_names_missing_setting(client, import_plugin, monkeypatch):
    monkeypatch.delenv(KEY_ENV)

    body = client.post(VALIDATE_URL, json={"pluginId": "importtest", "source": SOURCE}).json()

    assert body["isValid"] is False
    assert KEY_ENV in body["error"]


def test_plugin_status_shows_why_it_is_unavailable_without_leaking_the_key(client, import_plugin, monkeypatch):
    """設定状況を、無効・キー不足・利用可能で区別し、キーの値は返さない"""

    def status():
        response = client.get("/admin/plugins/importtest")
        assert "plugin-secret" not in response.text
        body = response.json()
        setting = body["settings"][0]
        assert (setting["key"], setting["label"], setting["required"]) == (KEY_ENV, "テスト用キー", True)
        return body["isEnabled"], body["isAvailable"], setting["isConfigured"], " ".join(body["missingSettings"])

    assert status() == (True, True, True, "")

    monkeypatch.setenv(KEY_ENV, "")
    enabled, available, configured, missing = status()
    assert (enabled, available, configured) == (True, False, False)
    assert KEY_ENV in missing and ENABLE_ENV not in missing

    monkeypatch.setenv(KEY_ENV, "plugin-secret")
    monkeypatch.delenv(ENABLE_ENV)
    enabled, available, configured, missing = status()
    assert (enabled, available, configured) == (False, False, True)
    assert ENABLE_ENV in missing and KEY_ENV not in missing


ROUTES = [
    ("GET", "", None),
    ("POST", "/validate-source", {"pluginId": "importtest", "source": SOURCE}),
    ("POST", "/import", {"source": SOURCE, "fileName": "new-id"}),
    ("POST", "/preview", {"source": SOURCE}),
]


@pytest.mark.parametrize(("method", "suffix", "body"), ROUTES)
def test_unknown_plugin_returns_404(client, import_plugin, method, suffix, body):
    assert client.request(method, f"/admin/plugins/absent{suffix}", json=body).status_code == 404


@pytest.mark.parametrize(("method", "suffix", "body"), ROUTES)
def test_plugin_routes_require_admin_key(client, import_plugin, method, suffix, body):
    client.app.dependency_overrides.clear()

    with patch.object(admin_report.settings, "ADMIN_API_KEY", "admin-test-key"):
        for headers in ({}, {"x-api-key": "wrong-key"}):
            assert client.get("/admin/plugins", headers=headers).status_code == 401
            response = client.request(method, f"/admin/plugins/importtest{suffix}", json=body, headers=headers)
            assert response.status_code == 401
        assert import_plugin.calls == []
        assert client.get("/admin/plugins", headers={"x-api-key": "admin-test-key"}).status_code == 200
