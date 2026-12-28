"""レポートの複製（再利用）を、設定・入力・一覧の実ファイルで通して確かめるテスト。

偽物にするのは analysis-core のプロセス起動とストレージだけにする。
"""

import csv
import json
import os
import re
import sys
import time
from types import SimpleNamespace

import pytest
from analysis_core import __main__ as analysis_core_cli
from fastapi import HTTPException

from src.schemas.admin_report import (
    LLMGroupingOptions,
    PromptOverride,
    ReportDuplicateOverrides,
    ReportDuplicateRequest,
    ReportDuplicateReuse,
)
from src.services import report_duplicate, report_launcher, report_status
from src.services.report_duplicate import duplicate_report

SOURCE = "source"
COPY = "copy"


def _config(**extra):
    return {
        "name": SOURCE,
        "input": SOURCE,
        "question": "元のタイトル",
        "intro": "元の概要",
        "provider": "openai",
        "model": "gpt-5.6-luna",
        "extraction": {"prompt": "抽出", "workers": 3, "limit": 2},
        "hierarchical_clustering": {"cluster_nums": [2, 4]},
        "hierarchical_overview": {"prompt": "概要"},
        "hierarchical_aggregation": {"sampling_num": 30},
        **extra,
    }


@pytest.fixture
def env(monkeypatch, tmp_path):
    env = SimpleNamespace(
        reports=tmp_path / "reports",
        configs=tmp_path / "configs",
        inputs=tmp_path / "inputs",
        remote={},  # ストレージ上のファイル: (種類, slug, ファイル名) -> 中身
        launched=[],
        launch_error=None,
    )
    for path in (env.reports, env.configs, env.inputs):
        path.mkdir()
    for module in (report_duplicate, report_launcher):
        monkeypatch.setattr(module.settings, "REPORT_DIR", env.reports)
        monkeypatch.setattr(module.settings, "CONFIG_DIR", env.configs)
        monkeypatch.setattr(module.settings, "INPUT_DIR", env.inputs)
    monkeypatch.setattr(report_status, "STATE_FILE", tmp_path / "report_status.json")
    monkeypatch.setattr(report_status, "_report_status", {})

    class FakeSync:
        def _restore(self, key, path):
            if key in env.remote:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(env.remote[key], encoding="utf-8")
            return key in env.remote

        def download_all_config_files_from_storage(self):
            return False not in [self._restore(k, env.configs / k[2]) for k in env.remote if k[0] == "configs"]

        def download_input_file(self, slug):
            return self._restore(("inputs", slug, f"{slug}.csv"), env.inputs / f"{slug}.csv")

        def download_report_artifacts(self, slug, names):
            return False not in [self._restore(("outputs", slug, name), env.reports / slug / name) for name in names]

    monkeypatch.setattr(report_duplicate, "ReportSyncService", FakeSync)

    def launch(cmd, slug, process_env):
        if env.launch_error:
            raise env.launch_error
        env.launched.append((cmd, slug, process_env.get("USER_API_KEY")))

    monkeypatch.setattr(report_launcher, "_launch_analysis_process", launch)
    return env


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _save_source(env, config=None):
    _write(env.configs / f"{SOURCE}.json", config or _config())
    _write(env.inputs / f"{SOURCE}.csv", "comment-id,comment-body\n1,一\n2,二\n")


def _duplicate(new_slug=COPY, reuse=False, user_api_key=None, **overrides):
    payload = ReportDuplicateRequest(
        new_slug=new_slug,
        overrides=ReportDuplicateOverrides(**overrides),
        reuse=ReportDuplicateReuse(enabled=reuse),
    )
    return duplicate_report(SOURCE, payload, user_api_key)


def _saved_config(env, slug=COPY):
    return json.loads((env.configs / f"{slug}.json").read_text(encoding="utf-8"))


def _entry(slug):
    return next(r for r in report_status.load_status_as_reports() if r.slug == slug)


def test_overrides_reach_the_saved_config_and_the_report_list(env):
    """画面で変えた項目が、analysis-core に渡す設定と一覧の両方に、正しい名前で入る"""
    _save_source(env)

    _duplicate(
        question="新しいタイトル",
        intro="新しい概要",
        model="gpt-5.6-terra",
        embedding_model="text-embedding-3-large",
        is_pubcom=True,
        enable_source_link=True,
        local_llm_address="llm.example:1234",
        cluster=[3, 9],
        # 複製元の設定に無い工程（ラベリング）のプロンプトも、その工程に入れる
        prompt=PromptOverride(extraction="E", initial_labelling="I", merge_labelling="M", overview="O"),
    )

    saved = _saved_config(env)
    assert saved["model"] == "gpt-5.6-terra"
    assert saved["embedding"] == {"model": "text-embedding-3-large"}
    assert saved["is_pubcom"] is True
    assert saved["enable_source_link"] is True
    assert saved["local_llm_address"] == "llm.example:1234"
    assert saved["hierarchical_clustering"]["cluster_nums"] == [3, 9]
    assert saved["extraction"] == {"prompt": "E", "workers": 3, "limit": 2}
    assert saved["hierarchical_initial_labelling"]["prompt"] == "I"
    assert saved["hierarchical_merge_labelling"]["prompt"] == "M"
    assert saved["hierarchical_overview"]["prompt"] == "O"

    entry = _entry(COPY)
    assert (entry.title, entry.description, entry.model) == ("新しいタイトル", "新しい概要", "gpt-5.6-terra")
    assert (entry.source_slug, entry.is_pubcom, entry.provider) == (SOURCE, True, "openai")
    assert (entry.token_usage, entry.token_usage_input, entry.token_usage_output) == (0, 0, 0)


def test_overrides_fill_sections_missing_from_the_source_config(env):
    config = _config()
    for section in ("extraction", "hierarchical_overview", "hierarchical_clustering"):
        del config[section]
    _save_source(env, config)

    _duplicate(cluster=[3, 9], prompt=PromptOverride(extraction="E", overview="O"))

    saved = _saved_config(env)
    assert saved["extraction"] == {"prompt": "E"}
    assert saved["hierarchical_overview"] == {"prompt": "O"}
    assert saved["hierarchical_clustering"]["cluster_nums"] == [3, 9]


def test_unspecified_overrides_keep_the_source_settings(env):
    _save_source(env, _config(is_pubcom=True, enable_source_link=True, local_llm_address="llm.example:1234"))

    _duplicate(prompt=PromptOverride())

    saved = _saved_config(env)
    changed = {key for key, value in _config().items() if saved[key] != value}
    assert changed == {"name", "input", "hierarchical_clustering"}  # clustering は umap_model の保存だけを切る
    assert saved["hierarchical_clustering"] == {"cluster_nums": [2, 4], "save_umap_model": False}
    assert (saved["is_pubcom"], saved["enable_source_link"]) == (True, True)
    assert saved["local_llm_address"] == "llm.example:1234"


def test_partial_llm_grouping_override_keeps_the_other_options(env):
    """分類枠のサンプル数だけを変えたとき、変えていない設定を null で上書きしない"""
    options = {"discovery_sample_size": 200, "assignment_batch_size": 25, "use_all_arguments": True}
    _save_source(env, _config(analysis_mode="llm_grouping", llm_grouping=options))

    _duplicate(llm_grouping=LLMGroupingOptions(discovery_sample_size=50))

    assert _saved_config(env)["llm_grouping"] == {**options, "discovery_sample_size": 50}


def test_analysis_core_receives_the_copied_config_and_directories(env, monkeypatch):
    """API が組み立てた起動コマンドを、本物の analysis-core の CLI に読ませる"""
    _save_source(env)
    _duplicate(user_api_key="user-key")
    [(cmd, slug, user_api_key)] = env.launched
    assert (slug, user_api_key) == (COPY, "user-key")
    assert cmd[1:3] == ["-m", "analysis_core"]

    received = {}

    def from_config(**kwargs):
        received.update(kwargs)
        raise RuntimeError("ここで止める")

    monkeypatch.setattr(analysis_core_cli.PipelineOrchestrator, "from_config", from_config)
    monkeypatch.setattr(sys, "argv", cmd[2:])
    analysis_core_cli.main()

    assert received["config_path"] == env.configs / f"{COPY}.json"
    assert received["output_base_dir"] == env.reports
    assert received["input_base_dir"] == env.inputs
    assert received["without_html"] is True
    assert received["only"] is None


def test_source_files_are_fetched_from_storage_when_the_disk_is_empty(env):
    """ローカルに何も無くても、ストレージの設定・入力・成果物から複製できる"""
    env.remote = {
        ("configs", SOURCE, f"{SOURCE}.json"): json.dumps(_config()),
        ("inputs", SOURCE, f"{SOURCE}.csv"): "comment-id,comment-body\n1,一\n",
        ("outputs", SOURCE, "args.csv"): "arg-id,argument\nA1_0,意見\n",
    }

    _duplicate(reuse=True)

    assert _saved_config(env)["question"] == "元のタイトル"
    assert (env.inputs / f"{COPY}.csv").read_text(encoding="utf-8") == "comment-id,comment-body\n1,一\n"
    assert (env.reports / COPY / "args.csv").read_text(encoding="utf-8") == "arg-id,argument\nA1_0,意見\n"
    assert _entry(COPY).warnings is None


def test_legacy_report_is_rebuilt_from_the_stored_result(env):
    """設定も入力 CSV も無い旧レポートは、結果ファイルの設定と意見から作り直す。使えない意見は飛ばす"""
    arguments = [
        "壊れた要素",
        {"arg_id": "A0", "argument": "  "},
        {"arg_id": "A1", "argument": None},
        {"arg_id": "A2_0", "argument": "意見 2", "url": "https://example.com/2"},
        {"arg-id": "A3_0", "argument": "意見 3", "url": 3},
        {"argument": "意見 4"},
    ]
    config = _config(enable_source_link=True, embedding={"model": "text-embedding-3-large"})
    env.remote = {
        ("outputs", SOURCE, "hierarchical_result.json"): json.dumps({"config": config, "arguments": arguments})
    }

    _duplicate()

    with open(env.inputs / f"{COPY}.csv", encoding="utf-8", newline="") as f:
        rows = [(r["comment-id"], r["comment-body"], r["url"]) for r in csv.DictReader(f)]
    assert rows == [("A2_0", "意見 2", "https://example.com/2"), ("A3_0", "意見 3", ""), ("5", "意見 4", "")]
    saved = _saved_config(env)
    assert saved["extraction"]["limit"] == 3
    assert saved["enable_source_link"] is True
    assert saved["embedding"] == {"model": "text-embedding-3-large"}


@pytest.mark.parametrize(
    ("result", "status_code"),
    [
        (None, 404),
        ({"arguments": []}, 404),
        ({"config": _config(), "arguments": []}, 404),
        ({"config": {"question": "必須項目が無い"}, "arguments": []}, 500),
    ],
    ids=["結果も無い", "設定が無い", "意見が無い", "設定が壊れている"],
)
def test_unusable_source_is_an_error_and_leaves_nothing(env, result, status_code):
    if result is not None:
        env.remote = {("outputs", SOURCE, "hierarchical_result.json"): json.dumps(result)}

    with pytest.raises(HTTPException) as error:
        _duplicate()

    assert error.value.status_code == status_code
    assert env.launched == []
    assert report_status.load_status_as_reports() == []
    for leftover in (env.configs / f"{COPY}.json", env.inputs / f"{COPY}.csv", env.reports / COPY):
        assert not leftover.exists()


def test_rejected_settings_leave_no_files_and_the_id_can_be_used_again(env):
    _save_source(env)
    with pytest.raises(HTTPException) as error:
        _duplicate(provider="openrouter")  # サーバ内埋め込みが必要
    assert error.value.status_code == 400
    assert not (env.inputs / f"{COPY}.csv").exists()

    assert _duplicate() == COPY


def test_launch_failure_is_reported_and_recorded_as_error(env):
    """起動に失敗した複製を processing のまま残さない。ロックも外す"""
    _save_source(env)
    env.launch_error = OSError("cannot start")

    with pytest.raises(HTTPException) as error:
        _duplicate()

    assert error.value.status_code == 500
    assert _entry(COPY).status.value == "error"
    status = json.loads((env.reports / COPY / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "error"
    assert "cannot start" in status["error"]
    assert not report_duplicate._lock_path(COPY).exists()


def test_aggregation_launch_failure_marks_the_report_as_error(env):
    """編集後の再集計を起動できなかったレポートを、処理中や不明な状態のまま残さない"""
    _save_source(env)
    _duplicate()
    env.launch_error = OSError("cannot start")

    assert report_launcher.execute_aggregation(COPY) is False

    assert _entry(COPY).status.value == "error"


def test_provider_change_skips_retired_embedding_models(env, monkeypatch):
    """提供終了・利用不可の埋め込みモデルを、替えた先のプロバイダの既定に選ばない"""
    rows = [
        {"value": "retired", "deprecated": True},
        {"value": "unavailable", "available": False},
        {"value": "current"},
    ]
    monkeypatch.setattr(report_duplicate, "models_for_provider", lambda provider, kind=None: rows)
    _save_source(env, _config(embedding={"model": "text-embedding-3-large"}))

    _duplicate(provider="gemini", model="gemini-x")

    assert _saved_config(env)["embedding"] == {"model": "current"}


def test_id_of_an_imported_csv_is_not_taken_over(env):
    """取り込み済みでまだレポートにしていない入力 CSV を、複製で上書きしない"""
    _save_source(env)
    _write(env.inputs / f"{COPY}.csv", "取り込み済み")

    with pytest.raises(HTTPException) as error:
        _duplicate()

    assert error.value.status_code == 409
    assert (env.inputs / f"{COPY}.csv").read_text(encoding="utf-8") == "取り込み済み"


@pytest.mark.parametrize(("reuse", "reused"), [(None, True), (True, True), (False, False)])
def test_intermediate_files_are_reused_unless_turned_off(env, reuse, reused):
    _save_source(env)
    _write(env.reports / SOURCE / "args.csv", "arg-id,argument")
    option = None if reuse is None else ReportDuplicateReuse(enabled=reuse)

    duplicate_report(SOURCE, ReportDuplicateRequest(new_slug=COPY, reuse=option))

    assert (env.reports / COPY / "args.csv").exists() is reused


def test_omitted_ids_are_generated_without_overwriting_earlier_copies(env):
    _save_source(env)

    slugs = [_duplicate(new_slug=None, question=f"{i} 回目") for i in range(3)]

    assert re.fullmatch(rf"{SOURCE}-copy-\d{{8}}", slugs[0])
    assert slugs == [slugs[0], f"{slugs[0]}-1", f"{slugs[0]}-2"]
    assert [_entry(slug).title for slug in slugs] == ["0 回目", "1 回目", "2 回目"]


# --- 同じ ID への複製が重なったとき（ロック） ---


def _hold_lock(age_seconds, content=None):
    """別のプロセスが age_seconds 前に取ったロックを置く"""
    lock = report_duplicate.acquire_duplicate_lock(COPY)
    created_at = time.time() - age_seconds
    if content is None:
        # 実際に書かれるロックの形のまま、取得時刻だけを過去にする
        content = json.dumps({**json.loads(lock.read_text(encoding="utf-8")), "created_at": created_at})
        lock.write_text(content, encoding="utf-8")
    else:
        lock.write_text(content, encoding="utf-8")
        os.utime(lock, (created_at, created_at))
    return lock


STALE = report_duplicate.LOCK_TTL_SECONDS + 60


@pytest.mark.parametrize("content", [None, "", "{}"], ids=["通常", "書きかけ", "時刻なし"])
def test_running_duplicate_blocks_the_same_id(env, content):
    _save_source(env)
    lock = _hold_lock(5, content)

    with pytest.raises(HTTPException) as error:
        _duplicate()

    assert error.value.status_code == 409
    assert lock.exists()
    assert env.launched == []


def test_lock_just_taken_is_not_expired(env):
    """取得したままのロック（書き換えなし）も、期限内として扱う"""
    lock = report_duplicate.acquire_duplicate_lock(COPY)
    os.utime(lock, (0, 0))  # ファイルの時刻ではなく、記録した取得時刻で判定する

    with pytest.raises(HTTPException) as error:
        report_duplicate.acquire_duplicate_lock(COPY)
    assert error.value.status_code == 409


@pytest.mark.parametrize("content", [None, "", "{}"], ids=["通常", "書きかけ", "時刻なし"])
def test_leftovers_of_a_crashed_duplicate_are_cleaned_and_retried(env, content):
    """途中で落ちた複製の残骸（ロック・設定・入力・成果物）を消して、同じ ID で作り直せる"""
    _save_source(env)
    _write(env.configs / f"{COPY}.json", {"question": "残骸"})
    _write(env.inputs / f"{COPY}.csv", "残骸")
    _write(env.reports / COPY / "args.csv", "残骸")
    _hold_lock(STALE, content)

    assert _duplicate() == COPY

    assert _saved_config(env)["question"] == "元のタイトル"
    assert not (env.reports / COPY / "args.csv").exists()
    assert not report_duplicate._lock_path(COPY).exists()
    assert (env.configs / f"{SOURCE}.json").exists()


def test_stale_lock_never_deletes_a_finished_report(env):
    """ロックだけが残っていても、一覧にあるレポートの成果物は消さない"""
    _save_source(env)
    _duplicate()
    _write(env.reports / COPY / "hierarchical_result.json", {"overview": "完成"})
    _hold_lock(STALE)

    with pytest.raises(HTTPException) as error:
        _duplicate()

    assert error.value.status_code == 409
    assert (env.reports / COPY / "hierarchical_result.json").exists()
    assert _entry(COPY).title == "元のタイトル"
