"""静的サイトの書き出し（POST /admin/reports/static-export）のテスト"""

import asyncio
import io
import json
import tempfile
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import ORJSONResponse
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

from src.routers import admin_report, meta, report, static_export
from src.services import report_status

URL = "/admin/reports/static-export"
ADMIN = {"x-api-key": "admin-test-key"}
PUBLIC = {"x-api-key": "public-test-key"}
# (slug, status, visibility)
REPORTS = [
    ("first", "ready", "public"),
    ("second", "ready", "public"),
    ("unlisted", "ready", "unlisted"),
    ("private", "ready", "private"),
    ("running", "processing", "public"),
    ("deleted", "deleted", "public"),
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """レポート・メタデータ・偽の shell assets・一時ファイルの置き場を、テストごとの場所に用意する。"""
    outputs, custom, default, assets, temporary = (
        tmp_path / name for name in ("outputs", "custom", "default", "assets", "temporary")
    )
    for directory in (outputs, custom, default, assets / "__shell__", assets / "meta", temporary):
        directory.mkdir(parents=True)

    state = {}
    for slug, status, visibility in REPORTS:
        state[slug] = {
            "slug": slug,
            "title": f"{slug} の題名",
            "description": "説明",
            "status": status,
            "visibility": visibility,
            "source_slug": "secret-source",
            "estimated_cost": 1.5,
        }
        (outputs / slug).mkdir()
        (outputs / slug / "hierarchical_result.json").write_text(
            json.dumps({"config": {"question": f"{slug} の質問"}, "overview": "概要", "clusters": [], "arguments": []}),
            encoding="utf-8",
        )
    (outputs / "first" / "visualization_config.json").write_text(
        json.dumps({"version": "1", "enabled_charts": ["scatterAll"], "default_chart": "scatterAll"}), encoding="utf-8"
    )
    status_file = tmp_path / "report_status.json"
    status_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    (default / "metadata.json").write_text(json.dumps({"reporter": "作成者"}), encoding="utf-8")
    for name in ("reporter.png", "icon.png", "ogp.png"):
        (default / name).write_bytes(f"default {name}".encode())
    for page in (assets / "index.html", assets / "__shell__" / "index.html"):
        page.write_text(
            '<html><head><link rel="icon" href="/reports/meta/icon.png"/></head><body>shell</body></html>',
            encoding="utf-8",
        )
    (assets / "_next").mkdir()
    (assets / "_next" / "app.js").write_bytes(b"shared")
    for name in ("reporter.png", "icon.png", "removed.png"):
        (assets / "meta" / name).write_bytes(b"old image from the build")

    monkeypatch.setattr(report_status, "STATE_FILE", status_file)
    monkeypatch.setattr(report.settings, "REPORT_DIR", outputs)
    monkeypatch.setattr(report.settings, "PUBLIC_API_KEY", PUBLIC["x-api-key"])
    monkeypatch.setattr(admin_report.settings, "ADMIN_API_KEY", ADMIN["x-api-key"])
    monkeypatch.setattr(static_export.settings, "STATIC_SHELL_ASSETS_DIR", assets)
    monkeypatch.setattr(meta, "CUSTOM_META_DIR", custom)
    monkeypatch.setattr(meta, "DEFAULT_META_DIR", default)
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    return tmp_path


@pytest.fixture
def client(env):
    # 本番のアプリ（src/main.py）と同じ JSON の変換にする
    app = FastAPI(default_response_class=ORJSONResponse)
    for module in (static_export, admin_report, report, meta):
        app.include_router(module.router)
    return TestClient(app)


def export(client, slugs=None) -> dict[str, bytes]:
    response = client.post(URL, headers=ADMIN, json={} if slugs is None else {"slugs": slugs})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == "attachment; filename=kouchou-ai.zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


@pytest.mark.parametrize("headers", [{}, {"x-api-key": "wrong"}, PUBLIC])
def test_requires_the_admin_key(client, headers):
    assert client.post(URL, headers=headers, json={}).status_code == 401


@pytest.mark.parametrize("slugs", [None, []])
def test_exports_every_ready_public_report_by_default(client, slugs):
    files = export(client, slugs)

    assert {name for name in files if name.startswith("data/")} == {
        "data/metadata.json",
        "data/reports.json",
        "data/reports/first.json",
        "data/reports/second.json",
    }
    # zip のルート直下に index.html があり、展開した場所をそのまま配信できる
    assert {"index.html", "first/index.html", "second/index.html", "_next/app.js"} <= files.keys()
    # 無いと、GitHub Pages が _next/ を配信しない
    assert ".nojekyll" in files
    everything = b"".join(files.values()).decode()
    for hidden in ("unlisted の", "private の", "running の", "deleted の", "secret-source"):
        assert hidden not in everything


def test_exported_json_matches_the_public_api(client):
    files = export(client)

    assert json.loads(files["data/metadata.json"]) == client.get("/meta/metadata.json").json()
    assert json.loads(files["data/reports.json"]) == client.get("/reports", headers=PUBLIC).json()
    body = json.loads(files["data/reports/first.json"])
    assert body == client.get("/reports/first", headers=PUBLIC).json()
    assert body["visualizationConfig"]["enabledCharts"] == ["scatterAll"]


def test_non_finite_numbers_become_null_like_the_public_api(client, env):
    """NaN や Infinity はブラウザが JSON として読めないので、公開 API と同じく null にする"""
    path = env / "outputs" / "first" / "hierarchical_result.json"
    result = json.loads(path.read_text(encoding="utf-8"))
    result["arguments"] = [
        {"arg_id": "A1", "argument": "意見", "x": float("nan"), "y": float("inf"), "p": 0, "cluster_ids": ["0"]}
    ]
    path.write_text(json.dumps(result), encoding="utf-8")

    exported = export(client, ["first"])["data/reports/first.json"].decode()

    assert "NaN" not in exported
    assert "Infinity" not in exported
    public = client.get("/reports/first", headers=PUBLIC).json()
    assert public["arguments"][0]["x"] is None
    assert json.loads(exported) == public


def test_exports_only_the_requested_reports(client):
    files = export(client, ["second", "unlisted", "unknown"])

    assert [r["slug"] for r in json.loads(files["data/reports.json"])] == ["second"]
    assert "first/index.html" not in files
    assert "unlisted/index.html" not in files


@pytest.mark.parametrize(
    ("slugs", "expected"),
    [
        ([], None),
        (["first", "second"], None),
        (["second", "unlisted", "running", "unknown", "unknown"], "unlisted,running,unknown"),
        # ヘッダーに書けない文字や区切りのカンマが入っていても、応答を壊さない
        (["first", "a,b", "日本\r\nX-Evil: 1"], "a%2Cb,%E6%97%A5%E6%9C%AC%0D%0AX-Evil%3A%201"),
    ],
)
def test_requested_reports_left_out_are_listed_in_a_header(client, slugs, expected):
    response = client.post(URL, headers=ADMIN, json={"slugs": slugs})

    assert response.status_code == 200
    assert response.headers.get("X-Skipped-Slugs") == expected
    assert "X-Evil" not in response.headers


@pytest.mark.parametrize("slugs", [["unlisted"], ["private"], ["running"], ["deleted"], ["../first"], [""]])
def test_returns_404_when_nothing_can_be_exported(client, slugs):
    assert client.post(URL, headers=ADMIN, json={"slugs": slugs}).status_code == 404


def test_replaces_images_fixed_at_build_time(client, env):
    files = export(client)

    # 見本の reporter.png は含めず、ビルド時の画像も残さない
    assert {name: data for name, data in files.items() if name.startswith("meta/")} == {
        "meta/icon.png": b"default icon.png",
        "meta/ogp.png": b"default ogp.png",
    }

    for name in ("reporter.png", "icon.png"):
        (env / "custom" / name).write_bytes(f"custom {name}".encode())
    files = export(client)
    assert files["meta/reporter.png"] == b"custom reporter.png"
    assert files["meta/icon.png"] == b"custom icon.png"
    assert files["meta/ogp.png"] == b"default ogp.png"
    # 元の assets は書き換えない
    assert (env / "assets" / "meta" / "icon.png").read_bytes() == b"old image from the build"


def test_html_has_description_and_ogp_image(client, env, monkeypatch):
    monkeypatch.setattr(static_export.settings, "NEXT_PUBLIC_SITE_URL", "https://example.org")
    (env / "custom" / "metadata.json").write_text(
        json.dumps({"reporter": "作成者", "message": "一覧の説明"}), encoding="utf-8"
    )

    files = export(client)

    for page, description in (("index.html", "一覧の説明"), ("first/index.html", "概要")):
        source = files[page].decode()
        assert f'<meta name="description" content="{description}"/>' in source
        assert '<meta property="og:image" content="https://example.org/reports/meta/ogp.png"/>' in source


@pytest.mark.parametrize("site_url", ["http://localhost:3000", "", "http://["])
def test_exports_without_ogp_image_when_the_site_url_is_unusable(client, monkeypatch, site_url):
    monkeypatch.setattr(static_export.settings, "NEXT_PUBLIC_SITE_URL", site_url)

    source = export(client)["first/index.html"].decode()

    assert '<meta name="description" content="概要"/>' in source
    assert "og:image" not in source


@pytest.mark.parametrize("missing", ["setting", "empty setting", "directory", "shell page"])
def test_missing_assets_return_503_with_the_reason(client, env, monkeypatch, missing):
    if missing == "setting":
        monkeypatch.setattr(static_export.settings, "STATIC_SHELL_ASSETS_DIR", None)
    elif missing == "empty setting":
        monkeypatch.setattr(static_export.settings, "STATIC_SHELL_ASSETS_DIR", Path(""))
    elif missing == "directory":
        monkeypatch.setattr(static_export.settings, "STATIC_SHELL_ASSETS_DIR", env / "nowhere")
    else:
        (env / "assets" / "__shell__" / "index.html").unlink()

    response = client.post(URL, headers=ADMIN, json={})

    assert response.status_code == 503
    reason = "is not set" if "setting" in missing else "does not contain a shell build"
    assert response.json()["detail"] == f"STATIC_SHELL_ASSETS_DIR {reason}"
    assert str(env) not in response.text


def test_missing_reporter_is_reported(client, env):
    (env / "default" / "metadata.json").unlink()

    response = client.post(URL, headers=ADMIN, json={})

    assert response.status_code == 409
    assert "reporter" in response.json()["detail"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("hierarchical_result.json", b"{broken"),
        ("hierarchical_result.json", b"\xff"),
        ("hierarchical_result.json", b'{"clusters": 1, "arguments": 1}'),
        ("visualization_config.json", b"\xff"),
    ],
    ids=["not-json", "not-utf8", "wrong-type", "config-not-utf8"],
)
def test_broken_report_is_named(client, env, name, content):
    (env / "outputs" / "second" / name).write_bytes(content)

    response = client.post(URL, headers=ADMIN, json={})

    assert response.status_code == 500
    assert "second" in response.json()["detail"]
    # 壊れたレポートを選ばなければ書き出せる
    assert "first/index.html" in export(client, ["first"])


def test_report_that_cannot_be_serialized_is_named(client, monkeypatch):
    load = static_export.load_public_report_body
    monkeypatch.setattr(
        static_export,
        "load_public_report_body",
        lambda slug, visibility: {"broken": object()} if slug == "second" else load(slug, visibility),
    )

    response = client.post(URL, headers=ADMIN, json={})

    assert response.status_code == 500
    assert "second" in response.json()["detail"]


def test_leaves_no_temporary_files(client, env, monkeypatch):
    created = []
    original = tempfile.TemporaryFile

    def record(*args, **kwargs):
        created.append(original(*args, **kwargs))
        return created[-1]

    monkeypatch.setattr(static_export.tempfile, "TemporaryFile", record)
    export(client)
    # assets に以前のデータが混ざっていると、組み立ての途中で失敗する
    (env / "assets" / "data").mkdir()
    response = client.post(URL, headers=ADMIN, json={})

    assert response.status_code == 409
    assert [archive.closed for archive in created] == [True]
    assert list(Path(tempfile.gettempdir()).iterdir()) == []


@pytest.mark.parametrize("fails_at", ["http.response.start", "http.response.body"])
def test_closes_the_temporary_file_when_the_client_disconnects(client, monkeypatch, fails_at):
    created = []
    original = static_export._build_zip

    def record(*args):
        archive, skipped = original(*args)
        created.append(archive)
        return archive, skipped

    monkeypatch.setattr(static_export, "_build_zip", record)
    request = iter([{"type": "http.request", "body": b"{}", "more_body": False}])

    async def receive():
        return next(request, {"type": "http.disconnect"})

    async def send(message):
        if message["type"] == fails_at:
            raise OSError("client disconnected")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": URL,
        "query_string": b"",
        "headers": [(b"x-api-key", ADMIN["x-api-key"].encode()), (b"content-type", b"application/json")],
    }

    with pytest.raises((OSError, ClientDisconnect)):
        asyncio.run(client.app(scope, receive, send))

    assert [archive.closed for archive in created] == [True]
