"""漏洩の確認・除去スクリプトの、見落としと途中失敗についてのテスト。

「漏れていない」「直した」と誤って伝えないことを、終了コードとファイルの中身で確かめる。
"""

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
SECRET = "sk-proj-THIS-IS-A-LEAKED-USER-KEY-1234"
CLEAN = {"config": {"question": "問い"}}
LEAKED = {"config": {"question": "問い", "user_api_key": SECRET}, "overview": "概要"}


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclass が sys.modules から module を引くため
    spec.loader.exec_module(module)
    return module


check = _load("check_report_secret_leak")
scrub = _load("scrub_report_secrets")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


# --- check_report_secret_leak.py ---


@pytest.fixture
def site():
    """path -> (Content-Type, 本文) を返すサーバー。/reports 以下は x-api-key を求める

    truncated に入れた path は、Content-Length より短い本文で切る
    """
    pages = {}
    truncated = set()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            allowed = not self.path.startswith("/reports") or self.headers.get("x-api-key") == "public-key"
            if self.path not in pages or not allowed:
                self.send_error(404 if allowed else 401)
                return
            content_type, body = pages[self.path]
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            if self.path in truncated:
                self.send_header("Content-Length", "1000000")
            self.end_headers()
            self.wfile.write((body if isinstance(body, str) else json.dumps(body)).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_port}", pages=pages, truncated=truncated)
    server.shutdown()
    server.server_close()


def _page(result):
    """Next.js のページと同じく、JSON を JS の文字列として埋め込む"""
    return f"<script>self.__next_f.push([1,{json.dumps(json.dumps(result))}])</script>"


@pytest.mark.parametrize(
    ("content_type", "render"),
    [
        ("text/html; charset=utf-8", _page),
        ("application/json", json.dumps),
        # JSON と名乗るが JSON として読めない応答も、本文から探す
        ("application/json", _page),
    ],
)
def test_check_url_finds_the_key_in_pages_and_json(site, capsys, content_type, render):
    site.pages["/leaked"] = (content_type, render(LEAKED))
    site.pages["/clean"] = (content_type, render(CLEAN))

    assert check.main([f"{site.url}/leaked"]) == 1
    assert check.main([f"{site.url}/clean"]) == 0
    out = capsys.readouterr().out
    assert f"[LEAK]  {site.url}/leaked" in out
    assert f"[OK]    {site.url}/clean" in out
    assert SECRET not in out


def test_check_accepts_https_urls(monkeypatch, capsys):
    monkeypatch.setattr(check, "http_get", lambda url, **kwargs: (_page(LEAKED), "text/html"))

    assert check.main(["https://viewer.example.com/my-report"]) == 1
    assert "https://viewer.example.com/my-report" in capsys.readouterr().out


def test_targets_that_could_not_be_checked_are_not_reported_as_clean(site, tmp_path, capsys):
    """取得できなかった対象は OK にせず、漏洩（1）とも区別できる終了コードにする"""
    clean = _write(tmp_path / "clean.json", CLEAN)
    broken = _write(tmp_path / "broken.json", "{broken")

    assert check.main([f"{site.url}/absent", str(clean), str(broken), str(tmp_path / "none.json")]) == 2
    out = capsys.readouterr().out
    assert "確認 4 件 / 漏洩あり 0 件 / エラー 3 件" in out
    assert out.count("[OK]") == 1
    assert "404" in out

    leaked = _write(tmp_path / "leaked.json", LEAKED)
    assert check.main([str(broken), str(leaked), str(leaked)]) == 1
    assert "漏洩あり 2 件 / エラー 1 件" in capsys.readouterr().out


def test_check_api_covers_named_and_listed_reports_once(site, capsys):
    """--all の一覧に出ない（限定公開の）slug も指定でき、重なった slug は 1 回だけ確認する"""
    site.pages["/reports"] = ("application/json", [{"slug": "listed"}, {"slug": "both"}])
    for slug in ("listed", "both"):
        site.pages[f"/reports/{slug}"] = ("application/json", CLEAN)
    site.pages["/reports/hidden"] = ("application/json", LEAKED)
    base = f"{site.url}/"  # 末尾の / は二重にならない

    assert check.main(["--api-base", base, "--api-key", "public-key", "--all", "hidden", "both"]) == 1
    out = capsys.readouterr().out
    assert "確認 3 件 / 漏洩あり 1 件 / エラー 0 件" in out
    assert f"[LEAK]  {site.url}/reports/hidden" in out

    assert check.main(["--api-base", base, "--api-key", "wrong", "both"]) == 2
    out = capsys.readouterr().out
    assert f"[ERROR] {site.url}/reports/both" in out
    assert "401" in out


@pytest.mark.parametrize(
    "listing",
    [
        None,  # 404
        ("text/html", "<html>maintenance</html>"),
        ("application/json", {"detail": "一覧ではない応答"}),
    ],
)
def test_check_all_reports_a_failed_listing_as_unreadable(site, tmp_path, capsys, listing):
    """一覧を取得できないときは、漏洩（1）でなく「読めなかった」（2）で終え、ほかの対象は確認する"""
    if listing:
        site.pages["/reports"] = listing
    site.pages["/reports/named"] = ("application/json", CLEAN)
    args = ["--api-base", site.url, "--api-key", "public-key", "--all"]

    assert check.main(args) == 2
    assert f"[ERROR] {site.url}/reports: " in capsys.readouterr().out

    assert check.main([*args, "named"]) == 2
    assert f"[OK]    {site.url}/reports/named" in capsys.readouterr().out

    _write(tmp_path / "local" / "hierarchical_result.json", LEAKED)
    assert check.main([*args, "--report-dir", str(tmp_path)]) == 1
    assert "漏洩あり 1 件 / エラー 1 件" in capsys.readouterr().out


def test_check_all_reports_an_unreachable_api_as_unreadable(capsys):
    # ポート 9 は誰も待ち受けていない
    assert check.main(["--api-base", "http://127.0.0.1:9", "--api-key", "public-key", "--all"]) == 2
    assert "[ERROR] http://127.0.0.1:9/reports: " in capsys.readouterr().out


def test_check_continues_after_a_target_that_breaks_while_reading(site, tmp_path, capsys):
    """途中で切れた応答や UTF-8 でないファイルでも止まらず、「読めなかった」（2）として残りを確認する"""
    site.truncated.update({"/reports/cut", "/cut"})
    site.pages["/reports"] = ("application/json", [{"slug": "cut"}, {"slug": "listed"}])
    site.pages["/reports/cut"] = site.pages["/cut"] = ("application/json", CLEAN)
    site.pages["/reports/listed"] = ("application/json", CLEAN)
    args = ["--api-base", site.url, "--api-key", "public-key", "--all"]

    assert check.main(args) == 2
    out = capsys.readouterr().out
    assert f"[ERROR] {site.url}/reports/cut: " in out
    assert f"[OK]    {site.url}/reports/listed" in out

    site.pages["/reports/listed"] = ("application/json", LEAKED)
    assert check.main(args) == 1

    not_utf8 = tmp_path / "utf16.json"
    not_utf8.write_text(json.dumps(CLEAN), encoding="utf-16")
    assert check.main([f"{site.url}/cut", str(not_utf8)]) == 2
    assert "漏洩あり 0 件 / エラー 2 件" in capsys.readouterr().out


def test_check_combines_api_and_report_dir(site, tmp_path, capsys):
    site.pages["/reports/remote"] = ("application/json", LEAKED)
    _write(tmp_path / "local" / "hierarchical_result.json", CLEAN)

    args = ["--api-base", site.url, "--api-key", "public-key", "remote", "--report-dir", str(tmp_path)]
    assert check.main(args) == 1
    assert "確認 2 件 / 漏洩あり 1 件" in capsys.readouterr().out


def test_check_shows_where_the_key_is_without_showing_the_key(tmp_path, capsys):
    data = {
        "config": {"runs": [{"question": "旧"}, {"user_api_key": SECRET}], "nested": {"user_api_key": "short-key1"}}
    }

    assert check.main([str(_write(tmp_path / "r.json", data))]) == 1

    out = capsys.readouterr().out
    assert "$.config.runs[1].user_api_key = " in out
    assert "$.config.nested.user_api_key = " in out
    # 長いキーは前後 4 文字まで、短いキーは 1 文字も出さない
    assert SECRET[:4] in out and SECRET[-4:] in out
    assert SECRET[:5] not in out and SECRET[-5:] not in out
    assert not any(char in out.split("nested.user_api_key = ")[1].splitlines()[0] for char in "short-key1")


@pytest.mark.parametrize("as_page", [False, True])
def test_internal_paths_are_shown_only_on_request(site, capsys, as_page):
    result = {"config": {"question": "問い", "_output_base_dir": "/srv/outputs", "_input_base_dir": "/srv/inputs"}}
    site.pages["/r"] = ("text/html", _page(result)) if as_page else ("application/json", result)

    assert check.main([f"{site.url}/r"]) == 0
    assert "/srv/" not in capsys.readouterr().out
    assert check.main([f"{site.url}/r", "--show-internal-paths"]) == 0
    out = capsys.readouterr().out
    assert "/srv/outputs" in out and "/srv/inputs" in out
    assert "問い" not in out


# --- scrub_report_secrets.py ---


@pytest.fixture
def services(monkeypatch):
    """API のストレージと公開ビューアの偽物。上げた時点のファイルの中身を記録する"""
    state = SimpleNamespace(uploads={}, posts=[], failing=set(), viewer_status=200)

    def upload_file(local_path, remote_path):
        if remote_path in state.failing:
            return False
        state.uploads[remote_path] = Path(local_path).read_text(encoding="utf-8")
        return True

    def post(url, json=None, timeout=None, **kwargs):
        state.posts.append((url, json, timeout))
        return SimpleNamespace(status_code=state.viewer_status)

    monkeypatch.setattr("src.services.storage.get_storage_service", lambda: SimpleNamespace(upload_file=upload_file))
    monkeypatch.setattr("requests.post", post)
    monkeypatch.setattr("src.config.settings.REVALIDATE_URL", "http://viewer.test/api/revalidate")
    monkeypatch.setattr("src.config.settings.REVALIDATE_SECRET", "shared-secret")
    return state


@pytest.fixture
def reports(tmp_path):
    root = tmp_path / "outputs"
    for slug in ("a", "b", "c"):
        _write(root / slug / "hierarchical_result.json", LEAKED)
    return root


def _leaked_slugs(root):
    return sorted(p.parent.name for p in root.glob("*/hierarchical_result.json") if SECRET in p.read_text("utf-8"))


def _scrub(root, *args):
    return scrub.main(["--report-dir", str(root), "--apply", "--no-backup", *args])


def test_scrub_continues_after_unreadable_reports(reports, capsys):
    """読めないレポートが混ざっていても残りを直し、失敗の件数と終了コードで知らせる"""
    _write(reports / "a" / "hierarchical_result.json", "{broken")
    _write(reports / "b" / "hierarchical_result.json", CLEAN)
    _write(reports / "0" / "hierarchical_result.json", "{broken")

    assert _scrub(reports) == 1

    assert _leaked_slugs(reports) == []
    out = capsys.readouterr().out
    assert "対象 4 件 / 要修正 1 件 / エラー 2 件" in out
    assert "[ERROR] 0: " in out and "[ERROR] a: " in out


def test_scrub_limits_to_the_given_slugs_and_reports_unknown_ones(reports, capsys):
    assert _scrub(reports, "--slug", "a", "--slug", "typo", "--slug", "b") == 1

    assert _leaked_slugs(reports) == ["c"]
    out = capsys.readouterr().out
    assert "[ERROR] typo: " in out
    assert "対象 3 件 / 要修正 2 件 / エラー 1 件" in out


def test_scrub_uploads_cleaned_files_and_purges_the_viewer_cache(reports, services):
    _write(reports / "a" / "hierarchical_status.json", {"status": "error", "user_api_key": SECRET})

    assert _scrub(reports, "--slug", "a", "--slug", "b", "--sync-storage", "--revalidate") == 0

    assert sorted(services.uploads) == [
        "outputs/a/hierarchical_result.json",
        "outputs/a/hierarchical_status.json",
        "outputs/b/hierarchical_result.json",
    ]
    assert all(SECRET not in body for body in services.uploads.values())
    assert json.loads(services.uploads["outputs/a/hierarchical_result.json"]) == {**LEAKED, "config": CLEAN["config"]}
    assert [(url, body) for url, body, _ in services.posts] == [
        ("http://viewer.test/api/revalidate", {"tag": f"report-{slug}", "secret": "shared-secret"}) for slug in "ab"
    ]
    assert all(timeout for _, _, timeout in services.posts)


def test_scrub_reports_upload_failures_and_continues(reports, services, capsys):
    """上げられなかった分を成功と伝えない（再起動でストレージの漏洩ファイルが戻るため）"""
    services.failing = {"outputs/a/hierarchical_result.json", "outputs/b/hierarchical_result.json"}

    assert _scrub(reports, "--sync-storage") == 1

    assert list(services.uploads) == ["outputs/c/hierarchical_result.json"]
    out = capsys.readouterr().out
    assert "[ERROR] a: " in out and "[ERROR] b: " in out
    assert "エラー 2 件" in out
    assert "ストレージへ反映: outputs/a/" not in out
    assert services.posts == []  # --revalidate は指定していない


def test_scrub_rerun_uploads_files_that_failed_before(reports, services, capsys):
    """ローカルは修正済みでも、上げ直すまでは成功にしない。上げられたら成功にする"""
    remote = "outputs/a/hierarchical_result.json"
    services.failing = {remote}
    assert _scrub(reports, "--sync-storage") == 1
    assert _leaked_slugs(reports) == []

    assert _scrub(reports, "--sync-storage") == 1
    assert "[ERROR] a: " in capsys.readouterr().out

    services.failing = set()
    assert _scrub(reports, "--sync-storage") == 0
    assert SECRET not in services.uploads[remote]


def test_scrub_uploads_files_cleaned_without_sync_storage(reports, services):
    """--sync-storage を付け忘れて直した後でも、付けて再実行すればストレージが直る"""
    assert _scrub(reports) == 0
    assert services.uploads == {}

    assert _scrub(reports, "--sync-storage") == 0
    assert sorted(services.uploads) == [f"outputs/{slug}/hierarchical_result.json" for slug in "abc"]


def test_scrub_purges_the_viewer_cache_even_if_upload_fails(reports, services):
    """ローカルは直っているので、公開ページに残ったキャッシュは破棄する"""
    services.failing = {"outputs/a/hierarchical_result.json"}
    assert _scrub(reports, "--slug", "a", "--sync-storage", "--revalidate") == 1
    assert [body["tag"] for _, body, _ in services.posts] == ["report-a"]


def test_scrub_revalidate_failures_do_not_stop_the_rest(reports, services, capsys):
    services.viewer_status = 401

    assert _scrub(reports, "--revalidate") == 1

    assert _leaked_slugs(reports) == []
    assert len(services.posts) == 3
    assert services.uploads == {}  # --sync-storage は指定していない
    assert "エラー 3 件" in capsys.readouterr().out


def test_scrub_write_failure_keeps_the_original_and_no_copy_of_it(reports, monkeypatch, capsys):
    path = reports / "a" / "hierarchical_result.json"
    before = path.read_bytes()

    def refuse(src, dst):
        raise PermissionError("read only")

    monkeypatch.setattr(scrub.os, "replace", refuse)

    assert _scrub(reports, "--slug", "a") == 1
    assert path.read_bytes() == before
    assert [p.name for p in path.parent.iterdir()] == ["hierarchical_result.json"]
    assert "[ERROR] a: " in capsys.readouterr().out


def test_scrub_keeps_file_permissions_and_protects_backups(reports, tmp_path):
    path = reports / "a" / "hierarchical_result.json"
    path.chmod(0o640)
    backup = tmp_path / "backup"

    assert scrub.main(["--report-dir", str(reports), "--apply", "--backup-dir", str(backup)]) == 0

    assert path.stat().st_mode & 0o777 == 0o640
    # 退避先はキーを含むので、ほかの利用者に一覧も読み取りもさせない
    [backup_dir] = backup.glob("*/a")
    assert backup_dir.stat().st_mode & 0o077 == 0
    assert len(list(backup.glob("*/*/hierarchical_result.json"))) == 3


def test_scrub_dry_run_distinguishes_leaked_keys_from_internal_paths(reports, capsys):
    internal = {"config": {"question": "q", "runs": [{"_output_base_dir": "/srv", "error_stack_trace": "x"}]}}
    _write(reports / "b" / "hierarchical_result.json", internal)
    _write(reports / "c" / "public_result.json", LEAKED)

    assert scrub.main(["--report-dir", str(reports)]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert "[LEAK ] a: config.user_api_key" in lines
    assert "[PATH ] b: config.runs[0]._output_base_dir, config.runs[0].error_stack_trace" in lines
    assert any(line.startswith("[LEAK ] c/public_result.json: ") for line in lines)
    assert _leaked_slugs(reports) == ["a", "c"]


def test_scrub_uses_the_api_report_dir_by_default(reports, monkeypatch, capsys):
    monkeypatch.setattr("src.config.settings.REPORT_DIR", reports)
    assert scrub.main([]) == 0
    assert "要修正 3 件" in capsys.readouterr().out


def test_scrub_rejects_a_missing_report_dir(tmp_path):
    """打ち間違えたディレクトリを「対象 0 件」の成功にしない"""
    with pytest.raises(SystemExit) as error:
        scrub.main(["--report-dir", str(tmp_path / "typo")])
    assert error.value.code == 2


def test_scrub_finds_keys_anywhere_in_nested_lists(tmp_path):
    """配列の後ろの要素がきれいでも、前の要素のキーを見落とさない。status は入れ子の中でもキーだけを消す"""
    config = {"runs": [{"user_api_key": SECRET, "model": "m"}, {"model": "n"}]}
    result = _write(tmp_path / "r" / "hierarchical_result.json", {"config": config})
    history = [{"user_api_key": SECRET, "_output_base_dir": "/srv", "error_stack_trace": "x"}, {"status": "ok"}]
    status = _write(tmp_path / "r" / "hierarchical_status.json", {"history": history})

    assert _scrub(tmp_path) == 0

    assert json.loads(result.read_text("utf-8")) == {"config": {"runs": [{"model": "m"}, {"model": "n"}]}}
    assert json.loads(status.read_text("utf-8")) == {
        "history": [{"_output_base_dir": "/srv", "error_stack_trace": "x"}, {"status": "ok"}]
    }
