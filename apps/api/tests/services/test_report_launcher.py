import subprocess
import sys
import threading

import pytest

from src.schemas.admin_report import Comment, Prompt, ReportInput


class DummyThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


@pytest.fixture(autouse=True)
def invalidated(monkeypatch):
    """公開画面のキャッシュを消す通信を止め、対象の slug を記録する"""
    from src.services import report_launcher

    slugs = []
    monkeypatch.setattr(report_launcher, "invalidate_report_cache", slugs.append)
    return slugs


def make_report_input(**overrides) -> ReportInput:
    base = {
        "input": "dummy",
        "question": "q",
        "intro": "i",
        "model": "m",
        "provider": "p",
        "is_pubcom": False,
        "is_embedded_at_local": False,
        "local_llm_address": None,
        "prompt": Prompt(extraction="", initial_labelling="", merge_labelling="", overview=""),
        "workers": 1,
        "cluster": [1],
        "enable_source_link": False,
        "comments": [],
    }
    base.update(overrides)
    return ReportInput(**base)


def patch_subprocess_launch(monkeypatch):
    called = {}

    class DummyPopen:
        def __init__(self, *args, **kwargs):
            called["args"] = args[0]
            called["env"] = kwargs.get("env", {})

        def wait(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", DummyPopen)
    monkeypatch.setattr(threading, "Thread", DummyThread)
    return called


def test_build_config_defaults_to_hierarchical_mode():
    from src.services.report_launcher import _build_config

    report_input = make_report_input(
        prompt=Prompt(extraction="ex", initial_labelling="init", merge_labelling="merge", overview="ov"),
        cluster=[3, 6],
    )

    config = _build_config(report_input)

    assert config["analysis_mode"] == "hierarchical"
    # Web 経路は #515 の UMAP 再利用（CLI 専用）を使わないので umap_model.pkl を保存させない
    assert config["hierarchical_clustering"] == {"cluster_nums": [3, 6], "save_umap_model": False}
    assert config["hierarchical_initial_labelling"]["prompt"] == "init"
    assert config["hierarchical_merge_labelling"]["prompt"] == "merge"
    assert config["hierarchical_overview"] == {"prompt": "ov"}


def test_build_config_llm_grouping_mode_omits_hierarchical_only_sections():
    from src.services.report_launcher import _build_config

    report_input = make_report_input(
        analysis_mode="llm_grouping",
        prompt=Prompt(extraction="ex", initial_labelling="init", merge_labelling="merge", overview="ov"),
    )

    config = _build_config(report_input)

    assert config["analysis_mode"] == "llm_grouping"
    # hierarchical 専用セクションは analysis-core の config 検証で弾かれるため含めない
    assert "hierarchical_clustering" not in config
    assert "hierarchical_initial_labelling" not in config
    assert "hierarchical_merge_labelling" not in config
    # 共通ステップは残る
    assert config["extraction"]["prompt"] == "ex"
    assert config["hierarchical_overview"] == {"prompt": "ov"}
    assert "hierarchical_aggregation" in config


def test_build_config_passes_predefined_groups_without_filling_omitted_fields():
    from src.services.report_launcher import _build_config

    options = {
        "predefined_groups": [{"id": "traffic", "label": "交通", "description": "道路と鉄道"}, {"label": "福祉"}],
        "other_group_label": "そのほか",
    }

    config = _build_config(make_report_input(analysis_mode="llm_grouping", llm_grouping=options))

    assert config["llm_grouping"] == {"workers": 1, "discovery_sample_size": 200, **options}


def test_build_config_without_predefined_groups_adds_no_keys():
    from src.services.report_launcher import _build_config

    config = _build_config(make_report_input(analysis_mode="llm_grouping", llm_grouping={"assignment_batch_size": 10}))

    assert config["llm_grouping"] == {"workers": 1, "discovery_sample_size": 200, "assignment_batch_size": 10}


def test_build_config_hierarchical_ignores_predefined_groups():
    from src.services.report_launcher import _build_config

    config = _build_config(make_report_input(llm_grouping={"predefined_groups": [{"label": "交通"}]}))

    assert "llm_grouping" not in config


def test_build_config_includes_embedding_model_when_specified():
    from src.services.report_launcher import _build_config

    config = _build_config(make_report_input(embedding_model="text-embedding-3-large"))
    assert config["embedding"]["model"] == "text-embedding-3-large"


def test_build_config_original_comments_default_off_and_passes_opt_in():
    """元コメント本文の公開は既定 OFF。管理画面で ON にした時だけ analysis-core の config に渡る。"""
    from src.services.report_launcher import _build_config

    assert _build_config(make_report_input())["enable_original_comments"] is False
    assert _build_config(make_report_input(enable_original_comments=True))["enable_original_comments"] is True


def test_build_config_omits_embedding_section_when_not_specified():
    from src.services.report_launcher import _build_config

    # 未指定なら embedding セクションを置かず、analysis-core の既定に委ねる
    config = _build_config(make_report_input())
    assert "embedding" not in config


def test_save_input_file_writes_mixed_type_attributes_as_csv(tmp_path, monkeypatch):
    from src.services import report_launcher

    monkeypatch.setattr(report_launcher.settings, "INPUT_DIR", tmp_path)
    report_input = make_report_input(
        input="demo",
        comments=[
            Comment(id="c1", comment="first", attribute_group=1),
            Comment(id="c2", comment="second", attribute_group="label-a"),
        ],
    )

    input_path = report_launcher.save_input_file(report_input)

    lines = input_path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "comment-id,comment-body,source,url,attribute_group"
    assert lines[1].endswith(",1")
    assert lines[2].endswith(",label-a")


def test_user_api_key_propagation_to_env(monkeypatch):
    # user_api_keyが指定された場合、その値が環境変数USER_API_KEYにセットされてサブプロセスに渡ることを確認
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    report_input = make_report_input()
    report_launcher.launch_report_generation(report_input, user_api_key="test-key")
    assert called["env"]["USER_API_KEY"] == "test-key"
    assert called["args"][:3] == [sys.executable, "-m", "analysis_core"]
    assert "--without-html" in called["args"]


def test_env_user_api_key_not_set_when_user_api_key_not_provided(monkeypatch):
    # user_api_keyが指定されない場合、USER_API_KEYが環境変数にセットされずサブプロセスに渡らないことを確認
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    report_input = make_report_input()
    report_launcher.launch_report_generation(report_input)
    assert "USER_API_KEY" not in called["env"]
    assert "--without-html" in called["args"]


def test_env_user_api_key_not_set_when_user_api_key_empty(monkeypatch):
    # user_api_keyが空文字列の場合、USER_API_KEYが環境変数にセットされずサブプロセスに渡らないことを確認
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    report_input = make_report_input()
    report_launcher.launch_report_generation(report_input, user_api_key="")
    assert "USER_API_KEY" not in called["env"]
    assert "--without-html" in called["args"]


def test_user_api_key_propagation_to_env_in_aggregation(monkeypatch):
    # user_api_keyが指定された場合、その値が環境変数USER_API_KEYにセットされてサブプロセスに渡ることを確認（集約処理）
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    result = report_launcher.execute_aggregation("slug", user_api_key="test-key")
    assert called["env"]["USER_API_KEY"] == "test-key"
    assert called["args"][-2:] == ["--only", "hierarchical_aggregation"]
    assert result is True


def test_env_user_api_key_not_set_in_aggregation_when_user_api_key_not_provided(monkeypatch):
    # user_api_keyが指定されない場合、USER_API_KEYが環境変数にセットされずサブプロセスに渡らないことを確認（集約処理）
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    result = report_launcher.execute_aggregation("slug")
    assert "USER_API_KEY" not in called["env"]
    assert called["args"][-2:] == ["--only", "hierarchical_aggregation"]
    assert result is True


def test_launch_report_generation_from_config_uses_shared_command(monkeypatch, tmp_path):
    from src.services import report_launcher

    called = patch_subprocess_launch(monkeypatch)
    config_path = tmp_path / "demo.json"
    config_path.write_text("{}", encoding="utf-8")

    report_launcher.launch_report_generation_from_config(config_path, "demo")

    # #992: PATH 上の "python" ではなく、API を動かしているのと同一の
    # インタプリタ (sys.executable) で analysis_core を起動する。
    assert called["args"][:3] == [sys.executable, "-m", "analysis_core"]
    assert "--without-html" in called["args"]
    assert "--only" not in called["args"]


def test_launch_report_generation_from_config_runs_full_service_flow(monkeypatch, tmp_path):
    import json
    import subprocess
    import threading

    from src.services import report_launcher, report_status

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    input_dir = tmp_path / "inputs"
    data_dir = tmp_path / "data"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    input_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "extraction"},
                    {"step": "hierarchical_overview"},
                ],
                "previously_completed_jobs": [
                    {"step": "embedding"},
                ],
                "total_token_usage": 444,
                "token_usage_input": 170,
                "token_usage_output": 274,
            }
        ),
        encoding="utf-8",
    )
    config_path = config_dir / f"{slug}.json"
    config_path.write_text(
        json.dumps(
            {
                "provider": "openai",
                "model": "gpt-4o-mini",
                "question": "Existing title",
                "intro": "Existing description",
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_launcher.settings, "INPUT_DIR", input_dir)
    monkeypatch.setattr(report_status.settings, "DATA_DIR", data_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", data_dir / "report_status.json")

    report_status._report_status.clear()
    report_status._report_status[slug] = {
        "slug": slug,
        "source_slug": "origin-slug",
        "status": "processing",
        "title": "Existing title",
        "description": "Existing description",
        "is_pubcom": False,
        "visibility": "unlisted",
        "created_at": "2026-05-20T00:00:00+00:00",
        "token_usage": 10,
        "token_usage_input": 5,
        "token_usage_output": 5,
        "estimated_cost": 0.0,
        "provider": "openai",
        "model": "gpt-4o-mini",
    }
    report_status.save_status()

    calls = {"args": None, "env": None, "syncs": []}

    class DummyPopen:
        def __init__(self, *args, **kwargs):
            calls["args"] = args[0]
            calls["env"] = kwargs.get("env", {})

        def wait(self):
            return 0

    class ImmediateThread:
        def __init__(self, target=None, args=(), kwargs=None, **_):
            self.target = target
            self.args = args
            self.kwargs = kwargs or {}

        def start(self):
            self.target(*self.args, **self.kwargs)

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            calls["syncs"].append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            calls["syncs"].append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            calls["syncs"].append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            calls["syncs"].append(("status", None))

    monkeypatch.setattr(subprocess, "Popen", DummyPopen)
    monkeypatch.setattr(threading, "Thread", ImmediateThread)
    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_launcher.launch_report_generation_from_config(config_path, slug, user_api_key="test-key")

    updated = report_status._report_status[slug]
    assert calls["env"]["USER_API_KEY"] == "test-key"
    assert calls["args"][:3] == [sys.executable, "-m", "analysis_core"]
    assert "--without-html" in calls["args"]
    assert str(config_path) in calls["args"]
    assert updated["status"] == "ready"
    assert updated["source_slug"] == "origin-slug"
    assert updated["title"] == "Existing title"
    assert updated["description"] == "Existing description"
    assert updated["created_at"] == "2026-05-20T00:00:00+00:00"
    assert updated["token_usage"] == 444
    assert updated["token_usage_input"] == 170
    assert updated["token_usage_output"] == 274
    assert updated["provider"] == "openai"
    assert updated["model"] == "gpt-4o-mini"
    assert calls["syncs"] == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]


def test_launch_report_generation_runs_full_service_flow(monkeypatch, tmp_path):
    import json
    import subprocess
    import threading

    from src.schemas.admin_report import Comment, Prompt, ReportInput
    from src.services import report_launcher, report_status

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    input_dir = tmp_path / "inputs"
    data_dir = tmp_path / "data"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    input_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "extraction"},
                    {"step": "embedding"},
                ],
                "total_token_usage": 555,
                "token_usage_input": 222,
                "token_usage_output": 333,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_launcher.settings, "INPUT_DIR", input_dir)
    monkeypatch.setattr(report_status.settings, "DATA_DIR", data_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", data_dir / "report_status.json")

    report_status._report_status.clear()

    calls = {"args": None, "env": None, "syncs": []}

    class DummyPopen:
        def __init__(self, *args, **kwargs):
            calls["args"] = args[0]
            calls["env"] = kwargs.get("env", {})

        def wait(self):
            return 0

    class ImmediateThread:
        def __init__(self, target=None, args=(), kwargs=None, **_):
            self.target = target
            self.args = args
            self.kwargs = kwargs or {}

        def start(self):
            self.target(*self.args, **self.kwargs)

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            calls["syncs"].append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            calls["syncs"].append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            calls["syncs"].append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            calls["syncs"].append(("status", None))

    monkeypatch.setattr(subprocess, "Popen", DummyPopen)
    monkeypatch.setattr(threading, "Thread", ImmediateThread)
    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_input = ReportInput(
        input=slug,
        question="What changed?",
        intro="Investigate current comments",
        model="gpt-4o-mini",
        provider="openai",
        is_pubcom=False,
        is_embedded_at_local=False,
        local_llm_address=None,
        prompt=Prompt(extraction="ex", initial_labelling="init", merge_labelling="merge", overview="overview"),
        workers=2,
        cluster=[2, 4],
        enable_source_link=True,
        comments=[
            Comment(id="c1", comment="First comment", source="web", url="https://example.com/1"),
            Comment(id="c2", comment="Second comment", source="web", url="https://example.com/2"),
        ],
    )

    report_launcher.launch_report_generation(report_input, user_api_key="test-key")

    config_path = config_dir / f"{slug}.json"
    input_path = input_dir / f"{slug}.csv"
    updated = report_status._report_status[slug]

    assert calls["env"]["USER_API_KEY"] == "test-key"
    assert calls["args"][:3] == [sys.executable, "-m", "analysis_core"]
    assert "--without-html" in calls["args"]
    assert str(config_path) in calls["args"]
    assert config_path.exists()
    assert input_path.exists()
    assert updated["status"] == "ready"
    assert updated["title"] == "What changed?"
    assert updated["description"] == "Investigate current comments"
    assert updated["token_usage"] == 555
    assert updated["token_usage_input"] == 222
    assert updated["token_usage_output"] == 333
    assert updated["provider"] == "openai"
    assert updated["model"] == "gpt-4o-mini"
    assert calls["syncs"] == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]


def test_launch_report_generation_records_launch_error_payload(monkeypatch, tmp_path):
    import json

    import pytest

    from src.schemas.admin_report import Prompt, ReportInput
    from src.services import report_launcher

    slug = "launch-error"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    input_dir = tmp_path / "inputs"
    data_dir = tmp_path / "data"
    report_dir.mkdir(parents=True)
    config_dir.mkdir(parents=True)
    input_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_launcher.settings, "INPUT_DIR", input_dir)

    def raise_launch_error(*args, **kwargs):
        raise FileNotFoundError("python not found")

    monkeypatch.setattr(report_launcher, "_launch_analysis_process", raise_launch_error)

    report_input = ReportInput(
        input=slug,
        question="q",
        intro="i",
        model="m",
        provider="p",
        is_pubcom=False,
        is_embedded_at_local=False,
        local_llm_address=None,
        prompt=Prompt(extraction="", initial_labelling="", merge_labelling="", overview=""),
        workers=1,
        cluster=[1],
        enable_source_link=False,
        comments=[],
    )

    with pytest.raises(FileNotFoundError):
        report_launcher.launch_report_generation(report_input)

    status_data = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status_data["status"] == "error"
    assert status_data["current_job"] == "error"
    assert status_data["error"] == "Failed to launch analysis-core: python not found"
    assert status_data["error_log_path"] == "analysis.log"
    assert status_data["error_log_excerpt"] is None


def test_monitor_process_reads_workflow_status_and_syncs_outputs(monkeypatch, tmp_path):
    import json

    from src.services import report_launcher

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)

    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "extraction"},
                    {"step": "embedding"},
                ],
                "total_token_usage": 321,
                "token_usage_input": 123,
                "token_usage_output": 198,
            }
        ),
        encoding="utf-8",
    )
    (config_dir / f"{slug}.json").write_text(
        json.dumps({"provider": "openai", "model": "gpt-4o-mini"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)

    calls = {"statuses": [], "token_usage": None, "syncs": []}

    class DummyProcess:
        def wait(self):
            return 0

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            calls["syncs"].append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            calls["syncs"].append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            calls["syncs"].append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            calls["syncs"].append(("status", None))

    monkeypatch.setattr(
        report_launcher,
        "set_status_unless_deleted",
        lambda current_slug, status: calls["statuses"].append((current_slug, status)),
    )
    monkeypatch.setattr(
        report_launcher,
        "update_token_usage",
        lambda *args: calls.__setitem__("token_usage", args),
    )
    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_launcher._monitor_process(DummyProcess(), slug)

    assert calls["token_usage"] == (slug, 321, 123, 198, "openai", "gpt-4o-mini")
    assert calls["statuses"] == [(slug, "ready")]
    assert calls["syncs"] == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]


def test_monitor_process_marks_error_when_artifact_upload_fails(monkeypatch, tmp_path):
    # 成果物のアップロードが一部でも失敗したら ready にしない。ready のまま status だけが
    # リモートに上がると、再起動後に結果ファイルの無い ready レポートが残る。
    import json

    from src.services import report_launcher

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps({"status": "completed", "completed_jobs": []}),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)

    calls = {"statuses": [], "syncs": []}

    class DummyProcess:
        def wait(self):
            return 0

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            calls["syncs"].append(("report", value))
            return False

        def sync_input_file_to_storage(self, value):
            calls["syncs"].append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            calls["syncs"].append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            calls["syncs"].append(("status", None))

    monkeypatch.setattr(
        report_launcher,
        "set_status_unless_deleted",
        lambda current_slug, status: calls["statuses"].append((current_slug, status)),
    )
    monkeypatch.setattr(report_launcher, "update_token_usage", lambda *args: None)
    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_launcher._monitor_process(DummyProcess(), slug)

    assert calls["statuses"] == [(slug, "error")]
    # 失敗しても残りのアップロードは試み、最後に error になった status を同期する
    assert calls["syncs"] == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]
    status_data = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status_data["status"] == "error"
    assert status_data["error"] == report_launcher.UPLOAD_FAILED_ERROR


def test_monitor_process_preserves_existing_report_status_during_aggregation_rerun(monkeypatch, tmp_path):
    import json

    from src.services import report_launcher, report_status

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    data_dir = tmp_path / "data"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "extraction"},
                    {"step": "hierarchical_aggregation"},
                ],
                "previously_completed_jobs": [
                    {"step": "embedding"},
                ],
                "total_token_usage": 654,
                "token_usage_input": 210,
                "token_usage_output": 444,
            }
        ),
        encoding="utf-8",
    )
    (config_dir / f"{slug}.json").write_text(
        json.dumps({"provider": "openai", "model": "gpt-4o-mini"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_status.settings, "DATA_DIR", data_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", data_dir / "report_status.json")

    report_status._report_status.clear()
    report_status._report_status[slug] = {
        "slug": slug,
        "source_slug": None,
        "status": "processing",
        "title": "Existing title",
        "description": "Existing description",
        "is_pubcom": False,
        "visibility": "unlisted",
        "created_at": "2026-05-20T00:00:00+00:00",
        "token_usage": 111,
        "token_usage_input": 11,
        "token_usage_output": 100,
        "estimated_cost": 0.0,
        "provider": "openai",
        "model": "gpt-4o-mini",
    }
    report_status.save_status()

    syncs = []

    class DummyProcess:
        def wait(self):
            return 0

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            syncs.append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            syncs.append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            syncs.append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            syncs.append(("status", None))

    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_launcher._monitor_process(DummyProcess(), slug)

    updated = report_status._report_status[slug]
    assert updated["status"] == "ready"
    assert updated["title"] == "Existing title"
    assert updated["description"] == "Existing description"
    assert updated["created_at"] == "2026-05-20T00:00:00+00:00"
    assert updated["token_usage"] == 654
    assert updated["token_usage_input"] == 210
    assert updated["token_usage_output"] == 444
    assert updated["provider"] == "openai"
    assert updated["model"] == "gpt-4o-mini"
    assert syncs == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]


def test_monitor_process_persists_error_log_excerpt_when_process_fails(monkeypatch, tmp_path):
    import json

    from src.services import report_launcher

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)

    log_path = report_dir / slug / report_launcher.ANALYSIS_LOG_FILENAME
    log_path.write_text("line 1\nline 2\nRuntimeError: boom", encoding="utf-8")

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)

    calls = {"statuses": []}

    class DummyProcess:
        def wait(self):
            return 1

    monkeypatch.setattr(
        report_launcher,
        "set_status_unless_deleted",
        lambda current_slug, status: calls["statuses"].append((current_slug, status)),
    )

    report_launcher._monitor_process(DummyProcess(), slug)

    status_data = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status_data["status"] == "error"
    assert status_data["current_job"] == "error"
    assert status_data["error"] == "analysis-core exited with a non-zero status; see error_log_excerpt"
    assert status_data["error_log_path"] == report_launcher.ANALYSIS_LOG_FILENAME
    assert status_data["error_log_excerpt"] == "line 1\nline 2\nRuntimeError: boom"
    assert calls["statuses"] == [(slug, "error")]


@pytest.mark.parametrize("retcode", [-9, 137])
def test_monitor_process_reports_possible_oom_when_killed_by_sigkill(monkeypatch, tmp_path, retcode):
    """OOM kill（SIGKILL）で落ちたときは、メモリ不足の可能性をエラー文に出す。"""
    import json

    from src.services import report_launcher

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    (report_dir / slug / report_launcher.ANALYSIS_LOG_FILENAME).write_text("clustering 10%", encoding="utf-8")

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    statuses = []

    def fake_set_status_unless_deleted(current_slug, status):
        statuses.append((current_slug, status))
        return True

    monkeypatch.setattr(report_launcher, "set_status_unless_deleted", fake_set_status_unless_deleted)

    class DummyProcess:
        def wait(self):
            return retcode

    report_launcher._monitor_process(DummyProcess(), slug)

    status_data = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status_data["status"] == "error"
    assert "SIGKILL" in status_data["error"]
    assert "out of memory" in status_data["error"]
    assert status_data["error_log_excerpt"] == "clustering 10%"
    assert statuses == [(slug, "error")]


def test_execute_aggregation_runs_monitor_flow_and_preserves_existing_status(monkeypatch, tmp_path):
    import json
    import subprocess
    import threading

    from src.services import report_launcher, report_status

    slug = "demo"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    input_dir = tmp_path / "inputs"
    data_dir = tmp_path / "data"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    input_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)

    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "hierarchical_aggregation"},
                ],
                "total_token_usage": 777,
                "token_usage_input": 300,
                "token_usage_output": 477,
            }
        ),
        encoding="utf-8",
    )
    config_path = config_dir / f"{slug}.json"
    config_path.write_text(
        json.dumps({"provider": "openai", "model": "gpt-4o-mini"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_launcher.settings, "INPUT_DIR", input_dir)
    monkeypatch.setattr(report_status.settings, "DATA_DIR", data_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", data_dir / "report_status.json")

    report_status._report_status.clear()
    report_status._report_status[slug] = {
        "slug": slug,
        "source_slug": None,
        "status": "processing",
        "title": "Existing title",
        "description": "Existing description",
        "is_pubcom": False,
        "visibility": "unlisted",
        "created_at": "2026-05-20T00:00:00+00:00",
        "token_usage": 1,
        "token_usage_input": 1,
        "token_usage_output": 0,
        "estimated_cost": 0.0,
        "provider": "openai",
        "model": "gpt-4o-mini",
    }
    report_status.save_status()

    calls = {"args": None, "env": None, "syncs": []}

    class DummyPopen:
        def __init__(self, *args, **kwargs):
            calls["args"] = args[0]
            calls["env"] = kwargs.get("env", {})

        def wait(self):
            return 0

    class ImmediateThread:
        def __init__(self, target=None, args=(), kwargs=None, **_):
            self.target = target
            self.args = args
            self.kwargs = kwargs or {}

        def start(self):
            self.target(*self.args, **self.kwargs)

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            calls["syncs"].append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            calls["syncs"].append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            calls["syncs"].append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            calls["syncs"].append(("status", None))

    monkeypatch.setattr(subprocess, "Popen", DummyPopen)
    monkeypatch.setattr(threading, "Thread", ImmediateThread)
    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    result = report_launcher.execute_aggregation(slug, user_api_key="test-key")

    updated = report_status._report_status[slug]
    assert result is True
    assert calls["env"]["USER_API_KEY"] == "test-key"
    assert calls["args"][:3] == [sys.executable, "-m", "analysis_core"]
    assert calls["args"][-2:] == ["--only", "hierarchical_aggregation"]
    assert str(config_path) in calls["args"]
    assert updated["status"] == "ready"
    assert updated["title"] == "Existing title"
    assert updated["description"] == "Existing description"
    assert updated["token_usage"] == 777
    assert updated["token_usage_input"] == 300
    assert updated["token_usage_output"] == 477
    assert calls["syncs"] == [
        ("report", slug),
        ("input", slug),
        ("config", slug),
        ("status", None),
    ]


def test_execute_aggregation_records_launch_error_payload(monkeypatch, tmp_path):
    import json

    from src.services import report_launcher

    slug = "aggregation-error"
    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    (config_dir / f"{slug}.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)

    def raise_launch_error(*args, **kwargs):
        raise PermissionError("spawn blocked")

    monkeypatch.setattr(report_launcher, "_launch_analysis_process", raise_launch_error)

    result = report_launcher.execute_aggregation(slug)

    assert result is False
    status_data = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status_data["status"] == "error"
    assert status_data["current_job"] == "error"
    assert status_data["error"] == "Failed to launch analysis-core: spawn blocked"
    assert status_data["error_log_path"] == "analysis.log"
    assert status_data["error_log_excerpt"] is None


def test_recover_interrupted_reports_settles_processing_entries(monkeypatch, tmp_path):
    # 再起動で監視スレッドが失われると processing に固着し、再実行も複製もできなくなる。
    # 起動時に、成果物が完成していれば ready、それ以外は error に遷移させる。
    import json

    from src.services import report_launcher, report_status

    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    status_file = tmp_path / "report_status.json"

    def entry(slug, status):
        return {"slug": slug, "status": status, "title": "t", "description": "d", "visibility": "unlisted"}

    status_file.write_text(
        json.dumps(
            {
                "done": entry("done", "processing"),
                "halfway": entry("halfway", "processing"),
                "not-started": entry("not-started", "processing"),
                "old": entry("old", "ready"),
            }
        ),
        encoding="utf-8",
    )
    (report_dir / "done").mkdir()
    (report_dir / "done" / "hierarchical_status.json").write_text(json.dumps({"status": "completed"}), "utf-8")
    (report_dir / "done" / "hierarchical_result.json").write_text("{}", encoding="utf-8")
    (report_dir / "halfway").mkdir()
    (report_dir / "halfway" / "hierarchical_status.json").write_text(
        json.dumps({"status": "running", "current_job": "embedding"}), "utf-8"
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", status_file)

    syncs = []

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            syncs.append(("report", value))
            return True

        def sync_input_file_to_storage(self, value):
            syncs.append(("input", value))
            return True

        def sync_config_file_to_storage(self, value):
            syncs.append(("config", value))
            return True

        def sync_status_file_to_storage(self):
            syncs.append(("status", None))

    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)

    report_launcher.recover_interrupted_reports()

    saved = json.loads(status_file.read_text(encoding="utf-8"))
    assert saved["done"]["status"] == "ready"
    assert saved["halfway"]["status"] == "error"
    assert saved["not-started"]["status"] == "error"
    assert saved["old"]["status"] == "ready"
    for slug in ("halfway", "not-started"):
        payload = json.loads((report_dir / slug / "hierarchical_status.json").read_text(encoding="utf-8"))
        assert payload["status"] == "error"
        assert payload["error"] == report_launcher.INTERRUPTED_ERROR
    assert ("report", "done") in syncs
    assert syncs[-1] == ("status", None)


def test_recover_interrupted_reports_does_nothing_without_processing_entries(monkeypatch, tmp_path):
    import json

    from src.services import report_launcher, report_status

    status_file = tmp_path / "report_status.json"
    status_file.write_text(
        json.dumps({"old": {"slug": "old", "status": "ready", "title": "t", "description": "d"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(report_status, "STATE_FILE", status_file)

    def fail():
        raise AssertionError("ReportSyncService must not be used")

    monkeypatch.setattr(report_launcher, "ReportSyncService", fail)

    report_launcher.recover_interrupted_reports()

    assert json.loads(status_file.read_text(encoding="utf-8"))["old"]["status"] == "ready"


def _setup_deleted_report(monkeypatch, tmp_path, slug):
    import json

    from src.services import report_launcher, report_status

    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    data_dir = tmp_path / "data"
    (report_dir / slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    (report_dir / slug / "hierarchical_status.json").write_text(
        json.dumps({"status": "completed", "completed_jobs": [{"step": "hierarchical_aggregation"}]}),
        encoding="utf-8",
    )

    monkeypatch.setattr(report_launcher.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_launcher.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_status.settings, "DATA_DIR", data_dir)
    monkeypatch.setattr(report_status, "STATE_FILE", data_dir / "report_status.json")

    report_status._report_status.clear()
    report_status._report_status[slug] = {
        "slug": slug,
        "source_slug": None,
        "status": "deleted",
        "title": "t",
        "description": "d",
        "is_pubcom": False,
        "visibility": "public",
        "created_at": "2026-05-20T00:00:00+00:00",
    }
    report_status.save_status()

    class DummyReportSyncService:
        def sync_report_files_to_storage(self, value):
            return True

        def sync_input_file_to_storage(self, value):
            return True

        def sync_config_file_to_storage(self, value):
            return True

        def sync_status_file_to_storage(self):
            pass

    monkeypatch.setattr(report_launcher, "ReportSyncService", DummyReportSyncService)
    return report_dir


def test_monitor_process_invalidates_viewer_cache_only_after_process_exits(monkeypatch, tmp_path, invalidated):
    # 集計中に開かれた公開画面は古い結果をキャッシュするので、終わった後に消さないと古い本文が残る
    from src.services import report_launcher

    _setup_deleted_report(monkeypatch, tmp_path, "demo")
    invalidated_while_running = []

    class DummyProcess:
        def wait(self):
            invalidated_while_running.extend(invalidated)
            return 0

    report_launcher._monitor_process(DummyProcess(), "demo")

    assert invalidated_while_running == []
    assert invalidated == ["demo"]


def test_monitor_process_keeps_deleted_status_when_aggregation_completes(monkeypatch, tmp_path):
    # 再集計の実行中に削除されたレポートを、完了時に ready へ戻さない（削除前の公開状態で復活させない）
    import json

    from src.services import report_launcher, report_status

    slug = "demo"
    _setup_deleted_report(monkeypatch, tmp_path, slug)

    class DummyProcess:
        def wait(self):
            return 0

    report_launcher._monitor_process(DummyProcess(), slug)

    assert report_status._report_status[slug]["status"] == "deleted"
    saved = json.loads(report_status.STATE_FILE.read_text(encoding="utf-8"))
    assert saved[slug]["status"] == "deleted"


def test_monitor_process_keeps_deleted_status_when_process_fails(monkeypatch, tmp_path):
    from src.services import report_launcher, report_status

    slug = "demo"
    _setup_deleted_report(monkeypatch, tmp_path, slug)

    class DummyProcess:
        def wait(self):
            return 1

    report_launcher._monitor_process(DummyProcess(), slug)

    assert report_status._report_status[slug]["status"] == "deleted"


def test_monitor_process_keeps_deleted_status_when_upload_fails(monkeypatch, tmp_path):
    from src.services import report_launcher, report_status

    slug = "demo"
    _setup_deleted_report(monkeypatch, tmp_path, slug)
    monkeypatch.setattr(report_launcher, "_sync_report_artifacts_to_storage", lambda _slug: False)

    class DummyProcess:
        def wait(self):
            return 0

    report_launcher._monitor_process(DummyProcess(), slug)

    assert report_status._report_status[slug]["status"] == "deleted"
