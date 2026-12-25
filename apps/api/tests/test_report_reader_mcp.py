"""読み取り専用 MCP（report_reader_mcp.py）のテスト

mcp パッケージは API の依存に含まれない（requirements-mcp.txt で別に入れる）ため、
ツールの登録と起動だけを記録する偽物に差し替え、API への要求と接続先の検証を確かめる。
"""

import importlib
import inspect
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from types import ModuleType, SimpleNamespace

import httpx
import pytest

from src.schemas.report import ReportStatus

READER_KEY = "reader-test-key"
API_URL = "https://kouchou.example.com"
REPORT = {
    "slug": "city",
    "title": "市の意見",
    "created_at": None,
    "status": "error",
    "visibility": "private",
}
PROGRESS = {"slug": "city", "status": "processing", "current_step": "embedding", "estimated_cost_usd": 0.5}


class FakeFastMCP:
    started: list[tuple["FakeFastMCP", str]] = []

    def __init__(self, name):
        self.name = name
        self.tools = {}
        self.annotations = {}

    def tool(self, annotations=None):
        def register(function):
            self.tools[function.__name__] = function
            self.annotations[function.__name__] = annotations
            return function

        return register

    def run(self, transport):
        FakeFastMCP.started.append((self, transport))


@pytest.fixture
def mcp_script(monkeypatch):
    fastmcp = ModuleType("mcp.server.fastmcp")
    fastmcp.FastMCP = FakeFastMCP
    types = ModuleType("mcp.types")
    types.ToolAnnotations = SimpleNamespace
    for name, module in {
        "mcp": ModuleType("mcp"),
        "mcp.server": ModuleType("mcp.server"),
        "mcp.server.fastmcp": fastmcp,
        "mcp.types": types,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(FakeFastMCP, "started", [])
    monkeypatch.delenv("KOUCHOU_API_URL", raising=False)
    monkeypatch.setenv("REPORT_READER_API_KEY", READER_KEY)
    sys.modules.pop("report_reader_mcp", None)
    yield importlib.import_module("report_reader_mcp")
    sys.modules.pop("report_reader_mcp", None)


@pytest.fixture
def api(monkeypatch):
    """広聴AI の API の偽物。respond を差し替えて応答を決める。"""
    fake = SimpleNamespace(requests=[], respond=lambda request: httpx.Response(200, json={"reports": [REPORT]}))
    original = httpx.AsyncClient

    def handler(request):
        fake.requests.append(request)
        return fake.respond(request)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(**kw, transport=httpx.MockTransport(handler)))
    return fake


@pytest.fixture
def tools(mcp_script, api):
    return mcp_script.create_server(httpx.URL(API_URL), READER_KEY).tools


def test_only_read_only_tools_are_offered(mcp_script):
    server = mcp_script.create_server(httpx.URL(API_URL), READER_KEY)

    assert set(server.tools) == {"list_reports", "get_report_status"}
    assert all(a.readOnlyHint is True for a in server.annotations.values())


@pytest.mark.asyncio
async def test_list_reports_sends_key_and_filter(tools, api):
    result = await tools["list_reports"](status=ReportStatus.ERROR)

    assert [(r.slug, r.title, r.status) for r in result.reports] == [("city", "市の意見", ReportStatus.ERROR)]
    await tools["list_reports"]()
    filtered, unfiltered = api.requests
    assert str(filtered.url) == f"{API_URL}/admin/v1/reports?status=error"
    assert str(unfiltered.url) == f"{API_URL}/admin/v1/reports"
    for request in api.requests:
        assert (request.method, request.headers["x-api-key"]) == ("GET", READER_KEY)
        assert READER_KEY not in str(request.url)


@pytest.mark.asyncio
async def test_get_report_status_reads_the_requested_report(tools, api):
    api.respond = lambda request: httpx.Response(200, json=PROGRESS)

    result = await tools["get_report_status"](slug="city")

    assert result.model_dump(mode="json") == PROGRESS
    assert str(api.requests[0].url) == f"{API_URL}/admin/v1/reports/city/status"


def test_slug_is_restricted_to_a_single_path_segment(tools):
    """slug はパスに埋め込むので、別の API を指せる文字を型で拒む（MCP がこの型で引数を検証する）"""
    from pydantic import TypeAdapter, ValidationError

    slug = TypeAdapter(inspect.signature(tools["get_report_status"], eval_str=True).parameters["slug"].annotation)
    assert slug.validate_python("city-2026") == "city-2026"
    for bad in ("../reports", "a/b", "a?x=1", ""):
        with pytest.raises(ValidationError):
            slug.validate_python(bad)


@pytest.mark.asyncio
async def test_key_is_not_sent_to_redirect_target(tools, api):
    """別のホストへ転送されても、キーつきの要求を送り直さない"""
    api.respond = lambda request: httpx.Response(302, headers={"location": "https://attacker.example.com/"})

    with pytest.raises(RuntimeError, match="302"):
        await tools["list_reports"]()

    assert [r.url.host for r in api.requests] == ["kouchou.example.com"]


@pytest.mark.asyncio
async def test_key_is_not_sent_to_environment_proxy(mcp_script, monkeypatch):
    """環境変数のプロキシを経由せず、指定した API に直接つなぐ（ループバックの実サーバーで確かめる）"""
    received: list[tuple[str, str | None]] = []

    def serve(name):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append((name, self.headers.get("x-api-key")))
                body = json.dumps({"reports": [REPORT]}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        return server

    api_server, proxy = serve("api"), serve("proxy")
    try:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.server_port}")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        url = httpx.URL(f"http://127.0.0.1:{api_server.server_port}")

        result = await mcp_script.create_server(url, READER_KEY).tools["list_reports"]()
    finally:
        for server in (api_server, proxy):
            server.shutdown()
            server.server_close()

    assert result.reports[0].slug == "city"
    assert received == [("api", READER_KEY)]


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "expected"), [(401, "APIキー"), (404, "無効"), (503, "HTTP 503")])
async def test_http_errors_are_explained_without_response_body(tools, api, status, expected):
    api.respond = lambda request: httpx.Response(status, text="private server detail")

    for call in (tools["list_reports"](), tools["get_report_status"](slug="city")):
        with pytest.raises(RuntimeError, match=expected) as exc_info:
            await call
        assert "private" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_connection_and_format_errors_are_not_empty_results(tools, api):
    def refuse(request):
        raise httpx.ConnectError(f"refused {request.url}")

    api.respond = refuse
    with pytest.raises(RuntimeError, match="接続できません"):
        await tools["list_reports"]()

    api.respond = lambda request: httpx.Response(200, text="<html>login</html>")
    for call in (tools["list_reports"](), tools["get_report_status"](slug="city")):
        with pytest.raises(RuntimeError, match="互換性"):
            await call


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        (None, "http://127.0.0.1:8000"),
        ("http://localhost:9000", "http://localhost:9000"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        (API_URL, API_URL),
    ],
)
async def test_main_connects_to_configured_api(mcp_script, api, monkeypatch, configured, expected):
    if configured:
        monkeypatch.setenv("KOUCHOU_API_URL", configured)
    monkeypatch.setenv("REPORT_READER_API_KEY", f" {READER_KEY}\n")

    mcp_script.main()

    [(server, transport)] = FakeFastMCP.started
    assert transport == "stdio"
    await server.tools["list_reports"]()
    assert str(api.requests[0].url) == f"{expected}/admin/v1/reports"
    assert api.requests[0].headers["x-api-key"] == READER_KEY


@pytest.mark.parametrize(
    "url",
    [
        "http://kouchou.example.com",  # 平文でキーが流れる
        "ftp://127.0.0.1",
        "https://user:pass@kouchou.example.com",
        "https://kouchou.example.com/?a=1",
        "https://kouchou.example.com/#a",
        "https://",
        "kouchou.example.com",
        "",
        "http://[broken",
    ],
)
def test_main_refuses_unsafe_or_invalid_url(mcp_script, monkeypatch, url):
    monkeypatch.setenv("KOUCHOU_API_URL", url)

    with pytest.raises(SystemExit) as exc_info:
        mcp_script.main()

    assert "KOUCHOU_API_URL" in str(exc_info.value.code)
    assert FakeFastMCP.started == []


@pytest.mark.parametrize("key", [None, "", "  ", "two words", "全角キー"])
def test_main_refuses_missing_or_malformed_key(mcp_script, monkeypatch, key):
    if key is None:
        monkeypatch.delenv("REPORT_READER_API_KEY")
    else:
        monkeypatch.setenv("REPORT_READER_API_KEY", key)

    with pytest.raises(SystemExit) as exc_info:
        mcp_script.main()

    assert "REPORT_READER_API_KEY" in str(exc_info.value.code)
    assert FakeFastMCP.started == []
