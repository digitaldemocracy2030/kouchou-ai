"""レポートの登録・編集・分析の終了で一覧に残る中身と、public-viewer へのキャッシュ破棄の要求を確かめる。"""

import json
import os
import sys
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import requests

from src.schemas.admin_report import Prompt, ReportInput
from src.schemas.report import PublicReport, ReportStatus, ReportVisibility
from src.schemas.report_config import ReportConfigUpdate
from src.services import report_launcher, report_status
from src.services.model_catalog import price_for_model


@pytest.fixture
def env(tmp_path, monkeypatch):
    """1 件のレポートがある API と、キャッシュ破棄の要求を記録する偽の public-viewer"""
    env = SimpleNamespace(posts=[], viewer_error=None, status_code=200)
    monkeypatch.setattr(report_status, "STATE_FILE", tmp_path / "report_status.json")
    monkeypatch.setattr(report_status, "_report_status", {})
    monkeypatch.setattr(report_status, "sync_status_to_storage", lambda: None)
    monkeypatch.setattr(report_status.settings, "REVALIDATE_URL", "http://viewer.test/api/revalidate")
    monkeypatch.setattr(report_status.settings, "REVALIDATE_SECRET", "shared-secret")

    def post(url, json=None, timeout=None, **kwargs):
        env.posts.append((url, json, timeout))
        if env.viewer_error:
            raise env.viewer_error
        return SimpleNamespace(status_code=env.status_code, text="")

    monkeypatch.setattr(report_status.requests, "post", post)
    report_status.add_new_report_to_status(
        ReportInput(
            input="demo",
            question="元のタイトル",
            intro="元の概要",
            cluster=[2, 4],
            model="gpt-5.6-luna",
            workers=1,
            prompt=Prompt(extraction="e", initial_labelling="i", merge_labelling="m", overview="o"),
            comments=[],
            is_pubcom=True,
        )
    )
    return env


def _saved():
    return json.loads(report_status.STATE_FILE.read_text(encoding="utf-8"))["demo"]


def test_new_report_is_listed_as_unlisted_with_creation_time(env):
    [report] = report_status.load_status_as_reports()

    assert (report.slug, report.title, report.description) == ("demo", "元のタイトル", "元の概要")
    assert report.visibility == ReportVisibility.UNLISTED
    assert (report.token_usage, report.token_usage_input, report.token_usage_output) == (0, 0, 0)
    # 時差を含まない時刻だと、一覧の作成日時が閲覧者の時差だけずれる
    created_at = datetime.fromisoformat(report.created_at)
    assert created_at.tzinfo is not None
    assert abs(datetime.now(UTC) - created_at) < timedelta(minutes=5)
    assert PublicReport.from_report(report).is_pubcom is True


def test_editing_title_and_intro_updates_the_list_and_the_viewer(env):
    returned = report_status.update_report_config("demo", ReportConfigUpdate(question="新タイトル", intro="新概要"))

    assert (_saved()["title"], _saved()["description"]) == ("新タイトル", "新概要")
    assert (returned["title"], returned["description"]) == ("新タイトル", "新概要")
    [(url, body, timeout)] = env.posts
    assert url == "http://viewer.test/api/revalidate"
    assert body == {"tag": "report-demo", "secret": "shared-secret"}
    # 応答しない public-viewer で管理画面の保存を待たせ続けない
    assert timeout is not None and timeout <= 10


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        (ReportConfigUpdate(question="新タイトル"), ("新タイトル", "元の概要")),
        (ReportConfigUpdate(intro=""), ("元のタイトル", "")),
    ],
)
def test_fields_that_were_not_sent_are_kept(env, update, expected):
    report_status.update_report_config("demo", update)

    assert (_saved()["title"], _saved()["description"]) == expected


@pytest.mark.parametrize("failure", ["接続できない", "拒否された"])
def test_viewer_failure_does_not_undo_the_edit(env, failure):
    if failure == "接続できない":
        env.viewer_error = requests.exceptions.ConnectionError("down")
    else:
        env.status_code = 401

    report_status.update_report_config("demo", ReportConfigUpdate(question="新タイトル"))

    assert _saved()["title"] == "新タイトル"
    assert len(env.posts) == 1


def test_editing_an_unknown_report_changes_nothing(env):
    before = _saved()
    with pytest.raises(ValueError, match="absent"):
        report_status.update_report_config("absent", ReportConfigUpdate(question="x"))
    assert _saved() == before
    assert env.posts == []


def _listed():
    [report] = report_status.load_status_as_reports()
    return report


def test_estimated_cost_uses_the_price_of_the_model_that_ran(env):
    report_status.update_token_usage("demo", 3_000_000, 2_000_000, 1_000_000, "gemini", "gemini-2.5-flash")

    report = _listed()
    assert (report.token_usage, report.token_usage_input, report.token_usage_output) == (
        3_000_000,
        2_000_000,
        1_000_000,
    )
    assert (report.provider, report.model) == ("gemini", "gemini-2.5-flash")
    price = price_for_model("gemini", "gemini-2.5-flash")
    assert report.estimated_cost == pytest.approx(2 * price["input"] + price["output"])


@pytest.mark.parametrize("missing", range(4))
def test_cost_is_not_estimated_from_incomplete_usage(env, missing):
    usage = [10, 10, "gemini", "gemini-2.5-flash"]
    usage[missing] = None

    report_status.update_token_usage("demo", 20, *usage)

    assert _listed().token_usage == 20
    assert _listed().estimated_cost is None


@pytest.fixture
def pipeline(env, tmp_path, monkeypatch):
    """分析プロセスは本物を起動し、成果物の同期だけを偽物にする"""
    env.sync_error = None
    env.report_dir = tmp_path / "reports" / "demo"
    env.report_dir.mkdir(parents=True)
    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", tmp_path / "configs")

    class FakeSync:
        def _sync(self, *args):
            if env.sync_error:
                raise env.sync_error
            return True

        sync_report_files_to_storage = sync_input_file_to_storage = sync_config_file_to_storage = _sync

        def sync_status_file_to_storage(self):
            return True

    monkeypatch.setattr(report_launcher, "ReportSyncService", FakeSync)
    return env


def _run_analysis(code):
    """分析プロセスを起動し、終了を監視するスレッドが後始末まで終えるのを待つ"""
    running = set(threading.enumerate())
    report_launcher._launch_analysis_process([sys.executable, "-c", code], "demo", dict(os.environ))
    for monitor in set(threading.enumerate()) - running:
        monitor.join(timeout=15)
        assert not monitor.is_alive()
    return _listed().status


def test_output_of_a_failed_analysis_is_kept_for_the_admin(pipeline):
    code = "import sys; print('step 1 done', flush=True); print('reason of failure', file=sys.stderr); sys.exit(3)"

    assert _run_analysis(code) == ReportStatus.ERROR

    status = json.loads((pipeline.report_dir / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert "step 1 done" in status["error_log_excerpt"]
    assert "reason of failure" in status["error_log_excerpt"]


def test_successful_analysis_is_ready_only_when_its_files_were_stored(pipeline):
    assert _run_analysis("") == ReportStatus.READY

    report_status.set_status("demo", "processing")
    pipeline.sync_error = ConnectionError("unreachable")
    assert _run_analysis("") == ReportStatus.ERROR


@pytest.mark.parametrize(
    ("status_json", "has_result", "expected"),
    [
        ('{"status": "completed"}', True, ReportStatus.READY),
        ('{"status": "completed"}', False, ReportStatus.ERROR),
        ('{"status": "running"}', True, ReportStatus.ERROR),
        ("{broken", True, ReportStatus.ERROR),
        (None, True, ReportStatus.ERROR),
    ],
    ids=["完成", "結果が無い", "実行の途中", "記録が壊れている", "記録が無い"],
)
def test_restart_marks_only_finished_reports_as_ready(pipeline, status_json, has_result, expected):
    if status_json is not None:
        (pipeline.report_dir / "hierarchical_status.json").write_text(status_json, encoding="utf-8")
    if has_result:
        (pipeline.report_dir / "hierarchical_result.json").write_text("{}", encoding="utf-8")

    report_launcher.recover_interrupted_reports()

    assert _listed().status == expected
