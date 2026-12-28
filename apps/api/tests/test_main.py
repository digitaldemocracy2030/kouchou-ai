"""アプリ全体の組み立て（起動時の処理・本番での API 仕様の非公開・不審なアクセスの遮断・想定外の例外）のテスト"""

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src import main
from src.middleware.security_middleware import register_security_middleware

SPEC_PATHS = ["/openapi.json", "/docs", "/redoc"]


@pytest.fixture
def startup_calls(monkeypatch):
    """起動時の処理を、呼ばれた順に記録する偽物に差し替える（ストレージや実データに触れない）。"""
    calls: list[str] = []

    def record(name, result=None):
        def fake():
            calls.append(name)
            return result

        return fake

    monkeypatch.setattr(main, "initialize_from_storage", record("restore", True))
    monkeypatch.setattr(main, "load_status", record("load_status"))
    monkeypatch.setattr(main, "recover_interrupted_reports", record("recover"))
    return calls


@pytest.mark.parametrize(("environment", "expected"), [("production", 404), ("development", 200)])
@pytest.mark.parametrize("path", SPEC_PATHS)
def test_api_spec_is_hidden_only_in_production(environment, expected, path):
    """本番では、管理 API を含む一覧（OpenAPI 仕様・ドキュメント画面）を公開しない"""
    with patch.object(main.settings, "ENVIRONMENT", environment):
        client = TestClient(main.get_app())

    assert client.get(path).status_code == expected


@pytest.mark.parametrize("environment", ["production", "development"])
def test_startup_restores_files_before_recovering_interrupted_reports(startup_calls, environment):
    """ストレージからの復元 → status の読み込み → 中断したレポートの確定、の順で起動する"""
    with patch.object(main.settings, "ENVIRONMENT", environment):
        app = main.get_app()

    assert startup_calls == []
    with TestClient(app):
        assert startup_calls == ["restore", "load_status", "recover"]


def test_startup_continues_when_restore_fails(startup_calls, monkeypatch):
    """ストレージからの復元に失敗しても、中断したレポートを processing のまま残さない"""
    monkeypatch.setattr(main, "initialize_from_storage", lambda: False)

    with TestClient(main.get_app()):
        assert startup_calls == ["load_status", "recover"]


@pytest.mark.parametrize("path", ["/.env", "/.env.production", "/config.php", "/wp-login.php"])
def test_suspicious_paths_are_blocked_before_reaching_routes(path):
    app = FastAPI()
    reached: list[str] = []

    @app.get("/{path:path}")
    def catch_all(path: str):
        reached.append(path)
        return {"path": path}

    register_security_middleware(app)
    client = TestClient(app)

    assert client.get(path).status_code == 403
    assert reached == []
    # 無関係なパスは素通しする
    assert client.get("/reports/env").json() == {"path": "reports/env"}


def test_app_blocks_env_file_and_serves_healthcheck():
    """実際のアプリにも遮断が組み込まれている（未登録なら 404 になる）"""
    client = TestClient(main.app)

    assert client.get("/.env").status_code == 403
    assert client.get("/").json() == {"status": "ok"}


def test_unexpected_exception_does_not_leak_details(monkeypatch):
    """ルート側で受けていない例外は、内容を出さずに JSON の 500 で返す"""
    from src.routers import admin_report

    monkeypatch.setattr(admin_report.settings, "ADMIN_API_KEY", "admin-test-key")

    def broken():
        raise RuntimeError("/srv/private/path と sk-secret")

    monkeypatch.setattr(admin_report, "load_status_as_reports", broken)
    client = TestClient(main.app, raise_server_exceptions=False)

    response = client.get("/admin/reports", headers={"x-api-key": "admin-test-key"})

    assert response.status_code == 500
    assert "detail" in response.json()
    assert "private" not in response.text and "sk-secret" not in response.text
