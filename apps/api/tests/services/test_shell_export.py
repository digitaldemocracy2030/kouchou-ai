import json
from html.parser import HTMLParser

import pytest

from src.services.shell_export import is_public_site_url, package_shell, render_metadata


class Head(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.titles = []
        self.robots = []
        self.meta = {}
        self.in_title = False
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
            self.titles.append("")
        if tag == "meta" and dict(attrs).get("name") == "robots":
            self.robots.append(dict(attrs)["content"])
        if tag == "meta":
            name = dict(attrs).get("name") or dict(attrs)["property"]
            assert name not in self.meta, name
            self.meta[name] = dict(attrs)["content"]

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.titles[-1] += data


def test_metadata_escapes_text_without_rewriting_scripts():
    script = '<script>const text = "<title>RSC marker</title>";</script>'
    source = (
        '<html><head><title>old</title><meta name="robots" content="noindex"/>'
        + script
        + "</head><body>本文</body></html>"
    )
    title = '日本語 & "引用" </title><script>alert(1)</script>'
    output = render_metadata(source, title, noindex=False)
    assert Head(output).titles == [title]
    assert Head(output).robots == ["index, follow"]
    assert script in output
    assert output.endswith("</head><body>本文</body></html>")
    assert "<script>alert(1)</script>" not in output


@pytest.fixture
def assets(tmp_path):
    root = tmp_path / "assets"
    (root / "__shell__").mkdir(parents=True)
    (root / "_next").mkdir()
    for page in [root / "index.html", root / "__shell__/index.html"]:
        page.write_text("<html><head></head><body>shared shell</body></html>", encoding="utf-8")
    (root / "_next/shared.js").write_bytes(b"shared bytes")
    return root


def inputs():
    reports = [
        {"slug": "public", "status": "ready", "visibility": "public"},
        {"slug": "unlisted", "status": "ready", "visibility": "unlisted"},
    ]
    results = {
        r["slug"]: {"config": {"question": r["slug"] + ' 日本語 & "引用"'}, "visibility": r["visibility"]}
        for r in reports
    }
    return reports, results


def test_packages_distinct_metadata_and_preserves_assets(assets, tmp_path):
    reports, results = inputs()
    output = tmp_path / "site"
    package_shell(assets, output, {"reporter": "作成者"}, reports, results)
    for slug in results:
        head = Head((output / slug / "index.html").read_text(encoding="utf-8"))
        assert head.titles == [results[slug]["config"]["question"] + " - 作成者"]
        assert head.robots == ["noindex, nofollow" if slug == "unlisted" else "index, follow"]
        assert json.loads((output / "data/reports" / f"{slug}.json").read_text()) == results[slug]
    assert [r["slug"] for r in json.loads((output / "data/reports.json").read_text())] == ["public"]
    assert (output / "_next/shared.js").read_bytes() == (assets / "_next/shared.js").read_bytes()
    assert "<title>" not in (assets / "__shell__/index.html").read_text()
    # A new report uses the same prebuilt assets without any Node/build invocation.
    reports.append({"slug": "third", "status": "ready", "visibility": "public"})
    results["third"] = {"config": {"question": "第三の質問"}, "visibility": "public"}
    package_shell(assets, tmp_path / "second-site", {"reporter": "作成者"}, reports, results)
    assert (tmp_path / "second-site/_next/shared.js").read_bytes() == b"shared bytes"


@pytest.mark.parametrize("slug", ["../outside", "__shell__", "data", "_next"])
def test_rejects_slug_collisions_before_creating_output(assets, tmp_path, slug):
    with pytest.raises(ValueError):
        package_shell(assets, tmp_path / "site", {"reporter": "作成者"}, [{"slug": slug, "status": "ready"}], {})
    assert not (tmp_path / "site").exists()


def test_rejects_private_missing_and_conflicting_data(assets, tmp_path):
    reports, results = inputs()
    for visibility in ["private", "unlisted"]:
        results["public"]["visibility"] = visibility
        with pytest.raises(ValueError):
            package_shell(assets, tmp_path / "site", {"reporter": "作成者"}, reports, results)
        assert not (tmp_path / "site").exists()
    with pytest.raises(ValueError, match="Missing report body"):
        package_shell(assets, tmp_path / "site", {"reporter": "作成者"}, reports, {})


def test_refuses_to_reuse_an_old_package(assets, tmp_path):
    output = tmp_path / "site"
    output.mkdir()
    (output / "old.json").write_text("old report")
    with pytest.raises(ValueError, match="new directory"):
        package_shell(assets, output, {"reporter": "作成者"}, [], {})
    assert (output / "old.json").read_text() == "old report"


def test_cli_packages_canonical_json_without_application_imports(assets, tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    data = tmp_path / "input"
    (data / "reports").mkdir(parents=True)
    reports, results = inputs()
    for path, value in [(data / "metadata.json", {"reporter": "作成者"}), (data / "reports.json", reports)]:
        path.write_text(json.dumps(value), encoding="utf-8")
    for slug, body in results.items():
        (data / "reports" / f"{slug}.json").write_text(json.dumps(body), encoding="utf-8")
    script = Path(__file__).parents[2] / "src/services/shell_export.py"
    # Isolate the CLI from PYTHONPATH and installed site packages.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            str(script),
            "--assets",
            str(assets),
            "--data",
            str(data),
            "--output",
            str(tmp_path / "site"),
        ],
        check=True,
    )
    assert Head((tmp_path / "site/unlisted/index.html").read_text()).robots == ["noindex, nofollow"]


def test_refuses_assets_containing_previous_report_data(assets, tmp_path):
    (assets / "data").mkdir()
    with pytest.raises(ValueError, match="fresh shell build"):
        package_shell(assets, tmp_path / "site", {"reporter": "作成者"}, [], {})
    assert not (tmp_path / "site").exists()


def with_icon(assets, base_path=""):
    """実際の build:shell と同じく、画面のビルド時のベースパスが入ったアイコンの指定を置く"""
    for page in [assets / "index.html", assets / "__shell__/index.html"]:
        head = f'<head><link rel="icon" href="{base_path}/meta/icon.png" sizes="any"/></head>'
        page.write_text(f"<html>{head}<body></body></html>", encoding="utf-8")


def test_adds_description_without_a_site_url(assets, tmp_path):
    with_icon(assets)
    reports, results = inputs()
    overview = '"引用" & <b>強調</b>\n</head><script>alert(1)</script>'
    results["public"]["overview"] = overview
    site = tmp_path / "site"

    package_shell(assets, site, {"reporter": "作成者", "message": "一覧の'説明'"}, reports, results)

    report = (site / "public/index.html").read_text(encoding="utf-8")
    assert Head(report).meta["description"] == overview
    assert Head(report).meta["og:description"] == overview
    assert Head(report).meta["og:title"] == Head(report).titles[0]
    assert "<script>" not in report
    index = Head((site / "index.html").read_text(encoding="utf-8")).meta
    assert index["description"] == index["og:description"] == "一覧の'説明'"
    assert not {"og:image", "twitter:card"} & (index.keys() | Head(report).meta.keys())


@pytest.mark.parametrize("empty", [None, "", " \n"])
def test_omits_an_empty_description(assets, tmp_path, empty):
    reports, results = inputs()
    results["public"]["overview"] = empty
    package_shell(assets, tmp_path / "site", {"reporter": "作成者", "message": empty}, reports, results)
    for page in ("index.html", "public/index.html", "unlisted/index.html"):
        meta = Head((tmp_path / "site" / page).read_text(encoding="utf-8")).meta
        assert not {"description", "og:description"} & meta.keys()


@pytest.mark.parametrize("site_url", ["https://example.org", "https://example.org/"])
@pytest.mark.parametrize("base_path", ["", "/reports"])
def test_ogp_image_uses_the_base_path_of_the_built_shell(assets, tmp_path, site_url, base_path):
    with_icon(assets, base_path)
    reports, results = inputs()
    package_shell(assets, tmp_path / "site", {"reporter": "作成者"}, reports, results, site_url=site_url)
    for page in ("index.html", "public/index.html"):
        meta = Head((tmp_path / "site" / page).read_text(encoding="utf-8")).meta
        assert meta["og:image"] == f"https://example.org{base_path}/meta/ogp.png"
        assert meta["twitter:card"] == "summary_large_image"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.org", True),
        ("http://192.168.0.10:8080", True),
        ("http://[2001:db8::1]", True),
        ("", False),
        ("not a url", False),
        ("example.org", False),
        ("https://", False),
        ("https://exa mple.org", False),
        ("http://[", False),
        ("https://example.org:port", False),
        ("http://localhost:3000", False),
        ("http://127.0.0.1:3000", False),
        ("http://[::1]:3000", False),
        ("http://0.0.0.0", False),
    ],
)
def test_public_site_url(url, expected):
    assert is_public_site_url(url) is expected
