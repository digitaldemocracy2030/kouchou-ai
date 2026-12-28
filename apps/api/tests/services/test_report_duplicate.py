import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def test_duplicate_report_reuses_workflow_artifacts_and_launches_from_config(monkeypatch, tmp_path):
    from src.schemas.admin_report import ReportDuplicateOverrides, ReportDuplicateRequest, ReportDuplicateReuse
    from src.services import report_duplicate

    source_slug = "source"
    new_slug = "copy"

    report_dir = tmp_path / "reports"
    config_dir = tmp_path / "configs"
    input_dir = tmp_path / "inputs"
    (report_dir / source_slug).mkdir(parents=True)
    config_dir.mkdir(parents=True)
    input_dir.mkdir(parents=True)

    monkeypatch.setattr(report_duplicate.settings, "REPORT_DIR", report_dir)
    monkeypatch.setattr(report_duplicate.settings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(report_duplicate.settings, "INPUT_DIR", input_dir)

    source_config = {
        "name": source_slug,
        "input": source_slug,
        "question": "Source title",
        "intro": "Source description",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "extraction": {
            "workers": 2,
            "prompt": "extract",
        },
        "hierarchical_clustering": {
            "cluster_nums": [2, 4],
        },
    }
    (config_dir / f"{source_slug}.json").write_text(json.dumps(source_config), encoding="utf-8")
    (input_dir / f"{source_slug}.csv").write_text("comment-id,comment-body\n1,hello\n", encoding="utf-8")

    for name in report_duplicate.REUSE_ARTIFACTS:
        (report_dir / source_slug / name).write_text(name, encoding="utf-8")
    # analysis-core は完了記録に実行時の input などを global_params として残す。
    # global_params の無い記録は、それより前の版で書かれた status にある形式。
    global_params = {
        "input": source_slug,
        "question": "Source title",
        "intro": "Source description",
        "is_pubcom": None,
        "enable_source_link": None,
    }
    (report_dir / source_slug / "hierarchical_status.json").write_text(
        json.dumps(
            {
                "status": "completed",
                "completed_jobs": [
                    {"step": "extraction", "global_params": global_params},
                    {"step": "embedding", "global_params": global_params},
                ],
                "previously_completed_jobs": [
                    {"step": "hierarchical_clustering", "global_params": global_params},
                    {"step": "hierarchical_initial_labelling"},
                ],
            }
        ),
        encoding="utf-8",
    )
    (report_dir / source_slug / "hierarchical_result.json").write_text("{}", encoding="utf-8")
    (report_dir / source_slug / "hierarchical_overview.txt").write_text("overview", encoding="utf-8")

    launched = {}
    status_calls = []

    monkeypatch.setattr(report_duplicate, "slug_exists", lambda slug: False)
    monkeypatch.setattr(report_duplicate, "validate_slug", lambda slug: None)
    monkeypatch.setattr(
        report_duplicate,
        "add_new_report_to_status_from_config",
        lambda slug, config, source_slug=None: status_calls.append((slug, config, source_slug)),
    )
    monkeypatch.setattr(
        report_duplicate,
        "launch_report_generation_from_config",
        lambda config_path, slug, user_api_key=None: launched.update(
            {
                "config_path": config_path,
                "slug": slug,
                "user_api_key": user_api_key,
            }
        ),
    )

    payload = ReportDuplicateRequest(
        new_slug=new_slug,
        overrides=ReportDuplicateOverrides(question="Copied title"),
        reuse=ReportDuplicateReuse(enabled=True),
    )

    result = report_duplicate.duplicate_report(source_slug, payload, user_api_key="test-key")

    new_config_path = config_dir / f"{new_slug}.json"
    new_input_path = input_dir / f"{new_slug}.csv"
    new_output_dir = report_dir / new_slug

    assert result == new_slug
    assert new_config_path.exists()
    assert new_input_path.exists()
    assert launched == {
        "config_path": new_config_path,
        "slug": new_slug,
        "user_api_key": "test-key",
    }

    written_config = json.loads(new_config_path.read_text(encoding="utf-8"))
    assert written_config["name"] == new_slug
    assert written_config["input"] == new_slug
    assert written_config["question"] == "Copied title"
    assert written_config["intro"] == "Source description"

    for name in report_duplicate.REUSE_ARTIFACTS:
        assert (new_output_dir / name).exists(), f"{name} should be copied for reuse"
    copied_status = json.loads((new_output_dir / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert copied_status["completed_jobs"][0]["step"] == "extraction"
    assert copied_status["previously_completed_jobs"][0]["step"] == "hierarchical_clustering"
    # 入力 CSV は中身をそのままコピーしたので、記録上の入力名も新しい slug に読み替える。
    # 読み替えないと analysis-core が input の変更とみなし、抽出から全段を再実行する。
    copied_jobs = copied_status["completed_jobs"] + copied_status["previously_completed_jobs"]
    assert [job.get("global_params", {}).get("input") for job in copied_jobs] == [new_slug, new_slug, new_slug, None]
    # input 以外の記録は変えず、global_params の無い記録にも足さない
    assert copied_status["completed_jobs"][0]["global_params"]["question"] == "Source title"
    assert "global_params" not in copied_status["previously_completed_jobs"][1]
    # 元レポートの completed をそのまま引き継ぐと、新しいカードの進捗ポーリングが即座に止まる
    assert copied_status["status"] != "completed"
    assert not copied_status.get("current_job")
    assert not (new_output_dir / "hierarchical_result.json").exists()
    assert not (new_output_dir / "hierarchical_overview.txt").exists()

    assert status_calls == [(new_slug, written_config, source_slug)]


def test_build_analysis_core_config_preserves_embedding_model():
    """埋め込み config フォールバック経路でも source の embedding.model を引き継ぐ。

    config ファイルが無く hierarchical_result.json 埋め込み config から複製する時、
    embedding section が落ちると複製先が既定モデル(text-embedding-3-small)で
    embeddings を再生成し、異なるベクトル空間になってしまう回帰を防ぐ。
    normalize 済み config に混ざる source_code サブフィールドは再導入しない。
    """
    from src.services import report_duplicate

    embedded_config = {
        "input": "source",
        "question": "Source title",
        "intro": "Source description",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "extraction": {"prompt": "extract"},
        "hierarchical_overview": {"prompt": "overview"},
        "hierarchical_aggregation": {},
        "embedding": {"model": "text-embedding-3-large", "source_code": "some-normalized-code"},
    }

    config = report_duplicate._build_analysis_core_config_from_embedded_config(embedded_config)

    assert config["embedding"] == {"model": "text-embedding-3-large"}


def test_embedded_config_keeps_original_comments_flag():
    """複製元が元コメント公開を ON にしていたら、同じ入力データを使う複製先にも引き継ぐ。"""
    from src.services import report_duplicate

    embedded_config = {
        "input": "source",
        "question": "Source title",
        "intro": "Source description",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "enable_original_comments": True,
        "extraction": {"prompt": "extract"},
        "hierarchical_overview": {"prompt": "overview"},
        "hierarchical_aggregation": {},
    }

    config = report_duplicate._build_analysis_core_config_from_embedded_config(embedded_config)

    assert config["enable_original_comments"] is True


def test_apply_overrides_original_comments_flag():
    from src.schemas.admin_report import ReportDuplicateOverrides
    from src.services import report_duplicate

    config = {"analysis_mode": "hierarchical", "enable_original_comments": True}

    assert (
        report_duplicate._apply_overrides(dict(config), ReportDuplicateOverrides())["enable_original_comments"] is True
    )
    result = report_duplicate._apply_overrides(dict(config), ReportDuplicateOverrides(enable_original_comments=False))
    assert result["enable_original_comments"] is False


def test_apply_overrides_workers_reaches_labelling_steps():
    """複製で並列実行数を変えると、抽出だけでなく初期・統合ラベリングにも効く。

    作成時 (report_launcher._build_config) は workers を extraction と 2 つのラベリングに
    入れるので、複製でも同じ 3 か所に反映しないと、ラベリングが複製元の並列数で走る。
    """
    from src.schemas.admin_report import ReportDuplicateOverrides
    from src.services import report_duplicate

    config = {
        "analysis_mode": "hierarchical",
        "extraction": {"prompt": "extract", "workers": 30},
        "hierarchical_clustering": {"cluster_nums": [3, 6]},
        "hierarchical_initial_labelling": {"prompt": "initial", "sampling_num": 30, "workers": 30},
        "hierarchical_merge_labelling": {"prompt": "merge", "sampling_num": 30, "workers": 30},
        "hierarchical_overview": {"prompt": "overview"},
        "hierarchical_aggregation": {"sampling_num": 30},
    }

    result = report_duplicate._apply_overrides(config, ReportDuplicateOverrides(workers=2))

    assert result["extraction"]["workers"] == 2
    assert result["hierarchical_initial_labelling"]["workers"] == 2
    assert result["hierarchical_merge_labelling"]["workers"] == 2
    # sampling_num はラベリング・集計のサンプル数で、並列数とは別物なので変えない。
    assert result["hierarchical_initial_labelling"]["sampling_num"] == 30
    assert result["hierarchical_aggregation"]["sampling_num"] == 30


def test_apply_overrides_workers_does_not_create_labelling_sections_for_llm_grouping():
    """llm_grouping の config にはラベリングのセクションが無いので、workers の変更で作らない。"""
    from src.schemas.admin_report import ReportDuplicateOverrides
    from src.services import report_duplicate

    config = {
        "analysis_mode": "llm_grouping",
        "extraction": {"prompt": "extract", "workers": 30},
        "hierarchical_overview": {"prompt": "overview"},
        "hierarchical_aggregation": {"sampling_num": 30},
    }

    result = report_duplicate._apply_overrides(config, ReportDuplicateOverrides(workers=2))

    assert result["extraction"]["workers"] == 2
    assert "hierarchical_initial_labelling" not in result
    assert "hierarchical_merge_labelling" not in result


# ---------------------------------------------------------------------------
# 再利用での複製後に、analysis-core が中間成果物を本当に再利用するか
# ---------------------------------------------------------------------------

SOURCE_SLUG = "source"
NEW_SLUG = "copy"
COMMENT_COUNT = 5


@pytest.fixture
def reuse_env(monkeypatch, tmp_path):
    """複製元の作成から複製後の実行計画までを、一時ディレクトリの中で通すための準備"""
    pytest.importorskip("analysis_core")
    from src.services import report_duplicate, report_launcher

    env = SimpleNamespace(
        reports=tmp_path / "reports",
        configs=tmp_path / "configs",
        inputs=tmp_path / "inputs",
        launched=[],
    )
    for module in (report_duplicate, report_launcher):
        monkeypatch.setattr(module.settings, "REPORT_DIR", env.reports)
        monkeypatch.setattr(module.settings, "CONFIG_DIR", env.configs)
        monkeypatch.setattr(module.settings, "INPUT_DIR", env.inputs)
    # リモートのストレージは使わず、analysis-core のサブプロセスも起動しない
    monkeypatch.setattr(report_duplicate, "ReportSyncService", MagicMock())
    monkeypatch.setattr(report_duplicate, "slug_exists", lambda slug: False)
    monkeypatch.setattr(report_duplicate, "add_new_report_to_status_from_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        report_duplicate,
        "launch_report_generation_from_config",
        lambda config_path, slug, user_api_key=None: env.launched.append(config_path),
    )
    return env


def _create_source_report(analysis_mode: str, llm_grouping: dict | None = None):
    """管理画面からの新規作成と同じく、API の書き出し処理で複製元の設定と入力 CSV を作る"""
    from src.schemas.admin_report import Comment, Prompt, ReportInput
    from src.services.report_launcher import save_config_file, save_input_file

    report_input = ReportInput(
        input=SOURCE_SLUG,
        question="Q",
        intro="I",
        cluster=[2, 4],
        model="gpt-4o-mini",
        workers=1,
        prompt=Prompt(extraction="ex", initial_labelling="il", merge_labelling="ml", overview="ov"),
        comments=[Comment(id=str(i), comment=f"comment {i}") for i in range(COMMENT_COUNT)],
        provider="openai",
        analysis_mode=analysis_mode,
        llm_grouping=llm_grouping,
    )
    save_input_file(report_input)
    return save_config_file(report_input)


def _run_analysis_core(env, config_path, only=None) -> None:
    """analysis-core を本番と同じ入口（from_config → run_default）で動かし、複製元の status を書く

    LLM や埋め込みを呼ばないよう、ワークフローの実行だけを、各工程の成果物ファイルを書く偽物に差し替える。
    status の書き込み（完了記録・前回分の引き継ぎ）は本物の run_workflow が行う。
    """
    from analysis_core import PipelineOrchestrator
    from analysis_core.core import get_specs
    from analysis_core.plugin import StepOutputs
    from analysis_core.workflow.definition import StepResult, WorkflowResult

    orchestrator = PipelineOrchestrator.from_config(
        config_path,
        only=only,
        skip_interaction=True,
        without_html=True,
        validate_api_keys_early=False,
        output_base_dir=env.reports,
        input_base_dir=env.inputs,
    )
    output_dir = env.reports / orchestrator.config["output_dir"]
    specs = {spec["step"]: spec for spec in get_specs()}
    # ワークフローの工程名と、status・specs の工程名の対応（同名のものは省略）
    plan_step_names = {
        "clustering": "hierarchical_clustering",
        "initial_labelling": "hierarchical_initial_labelling",
        "merge_labelling": "hierarchical_merge_labelling",
        "overview": "hierarchical_overview",
        "aggregation": "hierarchical_aggregation",
        "visualization": "hierarchical_visualization",
    }

    class FileWritingEngine:
        def run(self, workflow, config, ctx, on_step_start=None, on_step_complete=None, skip_steps=None):
            result = WorkflowResult(workflow_id=workflow.id)
            for step in workflow.steps:
                on_step_start(step.id)
                if step.id in (skip_steps or set()):
                    step_result = StepResult(step_id=step.id, success=True, skipped=True)
                else:
                    # 本物の工程と同じく、spec が宣言する成果物（filename と extra_files）をすべて書く
                    spec = specs[plan_step_names.get(step.id, step.id)]
                    for name in (spec["filename"], *spec.get("extra_files", [])):
                        (output_dir / name).write_text(spec["step"], encoding="utf-8")
                    step_result = StepResult(step_id=step.id, success=True, outputs=StepOutputs())
                result.step_results[step.id] = step_result
                on_step_complete(step.id, step_result)
            return result

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("analysis_core.workflow.WorkflowEngine", FileWritingEngine)
        assert orchestrator.run_default().success


def _duplicate_with_reuse(env, overrides=None):
    """管理画面の「再利用」と同じ要求で複製し、analysis-core に渡す config のパスを返す"""
    from src.schemas.admin_report import ReportDuplicateOverrides, ReportDuplicateRequest, ReportDuplicateReuse
    from src.services import report_duplicate

    payload = ReportDuplicateRequest(
        new_slug=NEW_SLUG,
        overrides=ReportDuplicateOverrides(**overrides) if overrides else None,
        reuse=ReportDuplicateReuse(enabled=True),
    )
    report_duplicate.duplicate_report(SOURCE_SLUG, payload)
    return env.launched[-1]


def _plan(env, config_path) -> dict:
    """API が起動するコマンドに --dry-run を付けたときと同じく、書き込みなしで実行計画を出す"""
    from analysis_core.core import initialization

    config = initialization(
        config_path,
        skip_interaction=True,
        without_html=True,
        validate_api_keys_early=False,
        persist_status=False,
        output_base_dir=env.reports,
        input_base_dir=env.inputs,
    )
    return {step["step"]: step for step in config["plan"]}


@pytest.mark.parametrize("after_label_edit", [False, True], ids=["completed", "after-label-edit"])
@pytest.mark.parametrize(
    ("analysis_mode", "overrides", "expected_run"),
    [
        pytest.param("hierarchical", None, ["hierarchical_overview", "hierarchical_aggregation"], id="hierarchical"),
        pytest.param(
            "hierarchical",
            {"cluster": [3, 6]},
            [
                "hierarchical_clustering",
                "hierarchical_initial_labelling",
                "hierarchical_merge_labelling",
                "hierarchical_overview",
                "hierarchical_aggregation",
            ],
            id="hierarchical-cluster-changed",
        ),
        pytest.param("llm_grouping", None, ["hierarchical_overview", "hierarchical_aggregation"], id="llm_grouping"),
    ],
)
def test_duplicate_with_reuse_reruns_only_changed_steps(
    reuse_env, analysis_mode, overrides, expected_run, after_label_edit
):
    """再利用での複製では、変えていないステップの成果物を analysis-core がそのまま使う。

    複製は入力 CSV を新しい slug の名前でコピーするので、完了記録に残る入力名（複製元の slug）を
    読み替えないと、input が変わったとみなされて抽出から全段が再実行される。
    """
    source_config_path = _create_source_report(analysis_mode)
    _run_analysis_core(reuse_env, source_config_path)
    records = "completed_jobs"
    if after_label_edit:
        # 管理画面でラベルを直すと aggregation だけを再実行し、上流の記録は previously_completed_jobs に移る
        _run_analysis_core(reuse_env, source_config_path, only="hierarchical_aggregation")
        records = "previously_completed_jobs"
    status_path = reuse_env.reports / SOURCE_SLUG / "hierarchical_status.json"
    source_status = json.loads(status_path.read_text(encoding="utf-8"))
    source_extraction = next(job for job in source_status[records] if job["step"] == "extraction")
    assert source_extraction["global_params"]["input"] == SOURCE_SLUG

    new_config_path = _duplicate_with_reuse(reuse_env, overrides)

    plan = _plan(reuse_env, new_config_path)
    assert [step for step, decision in plan.items() if decision["run"]] == expected_run


SOURCE_GROUPS = [{"id": "traffic", "label": "交通"}, {"label": "福祉", "description": "介護と子育て"}]


@pytest.mark.parametrize(
    ("override", "expected_groups", "grouping_reruns"),
    [
        pytest.param(None, SOURCE_GROUPS, False, id="inherit"),
        pytest.param([{"label": "教育"}], [{"label": "教育"}], True, id="replace"),
        pytest.param([], [], True, id="back-to-automatic"),
    ],
)
def test_duplicate_inherits_or_replaces_predefined_groups(reuse_env, override, expected_groups, grouping_reruns):
    """複製は指定カテゴリを引き継ぎ、上書きすれば入れ替える。空の配列なら自動グルーピングに戻る"""
    options = {"predefined_groups": SOURCE_GROUPS, "other_group_label": "そのほか"}
    _run_analysis_core(reuse_env, _create_source_report("llm_grouping", options))

    overrides = None if override is None else {"llm_grouping": {"predefined_groups": override}}
    new_config_path = _duplicate_with_reuse(reuse_env, overrides)

    llm_grouping = json.loads(new_config_path.read_text(encoding="utf-8"))["llm_grouping"]
    assert llm_grouping["predefined_groups"] == expected_groups
    assert llm_grouping["other_group_label"] == "そのほか"
    plan = _plan(reuse_env, new_config_path)
    assert plan["llm_grouping"]["run"] is grouping_reruns
    assert plan["extraction"]["run"] is False


def test_duplicate_with_reuse_reruns_extraction_when_input_is_rebuilt(reuse_env):
    """複製元の入力 CSV が無く arguments から入力を作り直した場合は、中身が違うので抽出からやり直す"""
    source_config_path = _create_source_report("hierarchical")
    _run_analysis_core(reuse_env, source_config_path)
    (reuse_env.inputs / f"{SOURCE_SLUG}.csv").unlink()
    # 件数を元のコメント数と同じにし、extraction.limit の違いでは再実行にならないようにする
    arguments = [{"arg_id": f"A{i}_0", "argument": f"argument {i}"} for i in range(COMMENT_COUNT)]
    (reuse_env.reports / SOURCE_SLUG / "hierarchical_result.json").write_text(
        json.dumps({"arguments": arguments}), encoding="utf-8"
    )

    new_config_path = _duplicate_with_reuse(reuse_env)

    plan = _plan(reuse_env, new_config_path)
    assert plan["extraction"]["run"] is True
    assert plan["extraction"]["reason"] == "some parameters changed: input"


# v2.0.0 の API の _build_config が書いた config を最小化したもの（provider キーが無い）。
# v2.1.0 より前に作ったレポートの configs/<slug>.json はこの形のまま残っている。
LEGACY_V200_CONFIG = {
    "name": SOURCE_SLUG,
    "input": SOURCE_SLUG,
    "question": "Q",
    "intro": "intro",
    "model": "gpt-4o-mini",
    "is_pubcom": True,
    "extraction": {"prompt": "e", "workers": 2, "limit": COMMENT_COUNT},
    "hierarchical_clustering": {"cluster_nums": [3, 6]},
    "hierarchical_initial_labelling": {"prompt": "i", "sampling_num": 30, "workers": 2},
    "hierarchical_merge_labelling": {"prompt": "m", "sampling_num": 30, "workers": 2},
    "hierarchical_overview": {"prompt": "o"},
    "hierarchical_aggregation": {"sampling_num": 2},
}


@pytest.mark.parametrize("reuse_enabled", [True, False], ids=["reuse", "no-reuse"])
def test_duplicate_legacy_config_without_provider_runs_with_openai(reuse_env, monkeypatch, reuse_enabled):
    """provider の無い v2.0.x の config を複製しても、LLM のステップに provider=openai が渡る

    provider を補わないと、analysis-core が status に "provider": None を書き、
    抽出や overview が「Unknown provider: None」で失敗していた。
    """
    from analysis_core.compat import create_step_context_from_config
    from analysis_core.core import initialization

    from src.schemas.admin_report import ReportDuplicateRequest, ReportDuplicateReuse
    from src.services import report_duplicate

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    reuse_env.configs.mkdir(parents=True)
    reuse_env.inputs.mkdir(parents=True)
    (reuse_env.configs / f"{SOURCE_SLUG}.json").write_text(json.dumps(LEGACY_V200_CONFIG), encoding="utf-8")
    rows = "".join(f"c{i},comment {i}\n" for i in range(COMMENT_COUNT))
    (reuse_env.inputs / f"{SOURCE_SLUG}.csv").write_text("comment-id,comment-body\n" + rows, encoding="utf-8")
    (reuse_env.reports / SOURCE_SLUG).mkdir(parents=True)

    payload = ReportDuplicateRequest(new_slug=NEW_SLUG, reuse=ReportDuplicateReuse(enabled=reuse_enabled))
    report_duplicate.duplicate_report(SOURCE_SLUG, payload)
    new_config_path = reuse_env.launched[-1]

    assert json.loads(new_config_path.read_text(encoding="utf-8"))["provider"] == "openai"

    config = initialization(
        new_config_path,
        skip_interaction=True,
        without_html=True,
        output_base_dir=reuse_env.reports,
        input_base_dir=reuse_env.inputs,
    )
    # 工程（プラグイン）は StepContext の provider を使う
    ctx = create_step_context_from_config(config, output_base_dir=reuse_env.reports)
    assert ctx.provider == "openai"


# v4.0.0 のタグの API で作ったレポートの embeddings.pkl（pandas の DataFrame の pickle）を最小化したもの
LEGACY_PANDAS_EMBEDDINGS = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "analysis-core"
    / "tests"
    / "fixtures"
    / "legacy_embeddings_pandas_dataframe.pkl"
)


@pytest.mark.parametrize(
    ("overrides", "embedding_reruns"),
    [
        pytest.param({"cluster": [3, 6]}, True, id="cluster-changed"),
        pytest.param(None, False, id="unchanged"),
    ],
)
def test_duplicate_with_reuse_regenerates_legacy_pandas_embeddings(reuse_env, overrides, embedding_reruns):
    """v4.0.0 以前のレポート（embeddings.pkl が pandas の pickle）を再利用で複製する。

    pandas が無い今の環境では、この pickle を読むクラスタリングが「No module named 'pandas'」で
    失敗していた。クラスタリングが走る複製では embedding から作り直し、抽出（LLM）は再利用する。
    クラスタリングが走らない複製では作り直さない。
    """
    source_config_path = _create_source_report("hierarchical")
    _run_analysis_core(reuse_env, source_config_path)
    (reuse_env.reports / SOURCE_SLUG / "embeddings.pkl").write_bytes(LEGACY_PANDAS_EMBEDDINGS.read_bytes())

    new_config_path = _duplicate_with_reuse(reuse_env, overrides)

    plan = _plan(reuse_env, new_config_path)
    assert plan["extraction"]["run"] is False
    assert plan["embedding"]["run"] is embedding_reruns
    assert plan["hierarchical_clustering"]["run"] is embedding_reruns
    if embedding_reruns:
        assert "pandas" in plan["embedding"]["reason"]


def _setup_umap_saving_env(monkeypatch, tmp_path, source_config=None, embedded_config=None):
    """複製元を config ファイル、または hierarchical_result.json の埋め込み config で用意する。"""
    from src.services import report_duplicate

    env = SimpleNamespace(reports=tmp_path / "reports", configs=tmp_path / "configs", inputs=tmp_path / "inputs")
    (env.reports / "old").mkdir(parents=True)
    env.configs.mkdir(parents=True)
    env.inputs.mkdir(parents=True)
    monkeypatch.setattr(report_duplicate.settings, "REPORT_DIR", env.reports)
    monkeypatch.setattr(report_duplicate.settings, "CONFIG_DIR", env.configs)
    monkeypatch.setattr(report_duplicate.settings, "INPUT_DIR", env.inputs)
    if source_config is not None:
        (env.configs / "old.json").write_text(json.dumps(source_config), encoding="utf-8")
    else:
        (env.reports / "old" / "hierarchical_result.json").write_text(
            json.dumps({"config": embedded_config, "arguments": []}), encoding="utf-8"
        )
    (env.inputs / "old.csv").write_text("comment-id,comment-body\n1,hello\n", encoding="utf-8")
    for name in report_duplicate.REUSE_ARTIFACTS + ("hierarchical_status.json",):
        (env.reports / "old" / name).write_text("{}" if name.endswith(".json") else name, encoding="utf-8")

    monkeypatch.setattr(report_duplicate, "ReportSyncService", MagicMock())
    monkeypatch.setattr(report_duplicate, "slug_exists", lambda slug: False)
    monkeypatch.setattr(report_duplicate, "validate_slug", lambda slug: None)
    monkeypatch.setattr(report_duplicate, "add_new_report_to_status_from_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(report_duplicate, "launch_report_generation_from_config", lambda *args, **kwargs: None)
    return report_duplicate, env


# #1104 より前に API で作ったレポートの config ファイル（save_umap_model を持たない）
_CONFIG_WITHOUT_SAVE_FLAG = {
    "name": "old",
    "input": "old",
    "question": "Q",
    "intro": "I",
    "provider": "openai",
    "model": "gpt-4o-mini",
    "extraction": {"workers": 2, "prompt": "extract"},
    "hierarchical_clustering": {"cluster_nums": [2, 4]},
}


def _duplicate(report_duplicate, reuse: bool, cluster: list[int] | None):
    from src.schemas.admin_report import ReportDuplicateOverrides, ReportDuplicateRequest, ReportDuplicateReuse

    report_duplicate.duplicate_report(
        "old",
        ReportDuplicateRequest(
            new_slug="copy",
            reuse=ReportDuplicateReuse(enabled=reuse),
            overrides=ReportDuplicateOverrides(cluster=cluster),
        ),
    )


@pytest.mark.parametrize(("reuse", "cluster"), [(False, None), (False, [3, 9]), (True, [3, 9])])
def test_duplicate_from_config_file_without_save_flag_does_not_save_umap_model(monkeypatch, tmp_path, reuse, cluster):
    """複製元の config ファイルが save_umap_model を持たなくても、複製では umap_model.pkl を保存させない。

    clustering が再実行される複製（reuse 無効、またはクラスタ数の変更）で、analysis-core の既定 true が
    使われると、Web 経路では読まれない umap_model.pkl が保存・アップロードされる。
    """
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, source_config=_CONFIG_WITHOUT_SAVE_FLAG)

    _duplicate(report_duplicate, reuse, cluster)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert written["hierarchical_clustering"]["save_umap_model"] is False
    assert written["hierarchical_clustering"]["cluster_nums"] == (cluster or [2, 4])


@pytest.mark.parametrize("section", [None, "missing"])
def test_duplicate_hierarchical_config_without_clustering_section_does_not_save_umap_model(
    monkeypatch, tmp_path, section
):
    """hierarchical_clustering の無い（または null の）config でも、analysis-core の既定 true に任せない。"""
    source_config = {key: value for key, value in _CONFIG_WITHOUT_SAVE_FLAG.items() if key != "hierarchical_clustering"}
    if section is None:
        source_config["hierarchical_clustering"] = None
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, source_config=source_config)

    _duplicate(report_duplicate, reuse=False, cluster=None)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert written["hierarchical_clustering"] == {"save_umap_model": False}


def test_duplicate_keeps_explicit_save_umap_model_true(monkeypatch, tmp_path):
    """config に明示した save_umap_model: true（手で有効にしたもの）は、複製でも引き継ぐ。"""
    source_config = {
        **_CONFIG_WITHOUT_SAVE_FLAG,
        "hierarchical_clustering": {"cluster_nums": [2, 4], "save_umap_model": True},
    }
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, source_config=source_config)

    _duplicate(report_duplicate, reuse=False, cluster=None)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert written["hierarchical_clustering"]["save_umap_model"] is True


def test_duplicate_treats_null_save_umap_model_as_unset(monkeypatch, tmp_path):
    """save_umap_model: null は analysis-core では保存する扱いなので、未指定と同じく false にする。"""
    source_config = {
        **_CONFIG_WITHOUT_SAVE_FLAG,
        "hierarchical_clustering": {"cluster_nums": [2, 4], "save_umap_model": None},
    }
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, source_config=source_config)

    _duplicate(report_duplicate, reuse=False, cluster=None)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert written["hierarchical_clustering"]["save_umap_model"] is False


def test_duplicate_from_embedded_config_does_not_save_umap_model(monkeypatch, tmp_path):
    embedded = {
        "name": "old",
        "input": "old",
        "question": "Q",
        "intro": "I",
        "model": "gpt-4o-mini",
        "provider": "openai",
        "analysis_mode": "hierarchical",
        "extraction": {"prompt": "p", "workers": 1, "limit": 2},
        "hierarchical_clustering": {"cluster_nums": [2, 4]},
        "hierarchical_initial_labelling": {"prompt": "i", "sampling_num": 30, "workers": 1},
        "hierarchical_merge_labelling": {"prompt": "m", "sampling_num": 30, "workers": 1},
        "hierarchical_overview": {"prompt": "ov"},
        "hierarchical_aggregation": {"sampling_num": 5000},
    }
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, embedded_config=embedded)

    _duplicate(report_duplicate, reuse=False, cluster=None)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert written["hierarchical_clustering"] == {"cluster_nums": [2, 4], "save_umap_model": False}


@pytest.mark.parametrize("hide_option", ["hide_original_comments_where", "hidden_properties"])
def test_duplicate_from_embedded_config_keeps_hidden_attributes(monkeypatch, tmp_path, hide_option):
    """設定ファイルの無い旧レポートの複製でも、非公開にした属性などの設定を引き継ぐ。

    消えると、隠していた属性値のコメントが複製先で公開される。
    """
    pytest.importorskip("analysis_core")
    source_code = {"source_code": "def step(): ..."}  # 結果ファイルには実行時の情報も混ざっている
    attributes = {"properties": ["年代", "地域"], "categories": {"地域": {"東": "東側"}}}
    hidden = {"年代": ["10代"]}
    embedded = {
        "input": "old",
        "question": "Q",
        "intro": "I",
        "model": "gpt-4o-mini",
        "enable_original_comments": True,
        "extraction": {"prompt": "p", "limit": 2, **attributes, **source_code},
        "hierarchical_clustering": {"cluster_nums": [2, 4]},
        "hierarchical_overview": {"prompt": "ov"},
        "hierarchical_aggregation": {hide_option: hidden, **source_code},
    }
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, embedded_config=embedded)

    # 抽出を再利用できる記録があるので、分類の設定も外されない
    params = {"prompt": "p", "limit": 2, "properties": attributes["properties"], "model": "gpt-4o-mini"}
    job = {"step": "extraction", "completed": "2025-05-01T00:00:00", "params": params}
    (env.reports / "old" / "hierarchical_status.json").write_text(
        json.dumps({"status": "completed", "completed_jobs": [job]}), encoding="utf-8"
    )

    _duplicate(report_duplicate, reuse=True, cluster=None)

    config_text = (env.configs / "copy.json").read_text(encoding="utf-8")
    written = json.loads(config_text)
    assert written["enable_original_comments"] is True
    assert written["hierarchical_aggregation"][hide_option] == hidden
    assert {key: written["extraction"][key] for key in attributes} == attributes
    assert "source_code" not in config_text


@pytest.mark.parametrize("from_embedded", [True, False])
@pytest.mark.parametrize(("model", "extraction_runs"), [(None, False), ("gpt-5.6-luna", True)])
def test_duplicate_drops_removed_categories_only_when_extraction_runs(
    monkeypatch, tmp_path, from_embedded, model, extraction_runs
):
    """削除済みの extraction.categories は、抽出からやり直す複製でだけ外す（#1370）。

    残すと analysis-core が開始前に止める。抽出を再利用するなら、分類の結果が args.csv にあるので引き継ぐ。
    """
    orchestration = pytest.importorskip("analysis_core.core.orchestration")

    from src.schemas.admin_report import ReportDuplicateOverrides, ReportDuplicateRequest

    categories = {"地域": {"東": "東側"}}
    hidden = {"年代": ["10代"]}
    source = {
        "input": "old",
        "question": "Q",
        "intro": "I",
        "model": "gpt-4o-mini",
        "extraction": {"prompt": "p", "limit": 2, "properties": ["年代"], "categories": categories},
        "hierarchical_clustering": {"cluster_nums": [2, 4]},
        "hierarchical_overview": {"prompt": "ov"},
        "hierarchical_aggregation": {"hidden_properties": hidden},
    }
    kind = "embedded_config" if from_embedded else "source_config"
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, **{kind: source})
    (env.inputs / "old.csv").write_text("comment-id,comment-body,年代\n1,hello,10代\n", encoding="utf-8")
    params = {"prompt": "p", "limit": 2, "properties": ["年代"], "model": "gpt-4o-mini"}
    job = {"step": "extraction", "completed": "2025-05-01T00:00:00", "params": params}
    status = {"status": "completed", "completed_jobs": [job]}
    (env.reports / "old" / "hierarchical_status.json").write_text(json.dumps(status), encoding="utf-8")
    warnings = []
    monkeypatch.setattr(
        report_duplicate.report_status, "add_report_warning", lambda slug, code: warnings.append((slug, code))
    )

    report_duplicate.duplicate_report(
        "old", ReportDuplicateRequest(new_slug="copy", overrides=ReportDuplicateOverrides(model=model))
    )

    config_path = env.configs / "copy.json"
    written = json.loads(config_path.read_text(encoding="utf-8"))
    assert written["extraction"].get("categories") == (None if extraction_runs else categories)
    assert written["extraction"]["properties"] == ["年代"]
    assert written["hierarchical_aggregation"]["hidden_properties"] == hidden
    expected = [("copy", report_duplicate.REMOVED_CATEGORIES_DROPPED_WARNING)] if extraction_runs else []
    assert warnings == expected

    # 起動した analysis-core が、開始前の検査で止まらない
    config = orchestration.initialization(
        config_path,
        skip_interaction=True,
        validate_api_keys_early=False,
        persist_status=False,
        output_base_dir=env.reports,
        input_base_dir=env.inputs,
    )
    assert next(step for step in config["plan"] if step["step"] == "extraction")["run"] is extraction_runs
    orchestration.validate_input_file(config, env.inputs, config["plan"])


def test_duplicate_llm_grouping_config_gets_no_clustering_section(monkeypatch, tmp_path):
    source_config = {
        key: value for key, value in _CONFIG_WITHOUT_SAVE_FLAG.items() if key != "hierarchical_clustering"
    } | {"analysis_mode": "llm_grouping", "llm_grouping": {"group_count": 5}}
    report_duplicate, env = _setup_umap_saving_env(monkeypatch, tmp_path, source_config=source_config)

    _duplicate(report_duplicate, reuse=False, cluster=None)

    written = json.loads((env.configs / "copy.json").read_text(encoding="utf-8"))
    assert "hierarchical_clustering" not in written


def test_ensure_source_artifacts_redownloads_empty_files(monkeypatch, tmp_path):
    """前回のダウンロード失敗などで 0 バイトになっている成果物は、無いものとして取り直す"""
    from src.services import report_duplicate

    monkeypatch.setattr(report_duplicate.settings, "REPORT_DIR", tmp_path)
    source_dir = tmp_path / SOURCE_SLUG
    source_dir.mkdir()
    (source_dir / "embeddings.pkl").write_bytes(b"")
    (source_dir / "args.csv").write_text("arg-id,argument\n", encoding="utf-8")

    sync_service = MagicMock()

    def download(slug, names):
        for name in names:
            (tmp_path / slug / name).write_bytes(b"downloaded")
        return True

    sync_service.download_report_artifacts.side_effect = download
    monkeypatch.setattr(report_duplicate, "ReportSyncService", lambda: sync_service)

    usable = report_duplicate._ensure_source_artifacts(SOURCE_SLUG, ("args.csv", "embeddings.pkl", "relations.csv"))

    sync_service.download_report_artifacts.assert_called_once_with(SOURCE_SLUG, ["embeddings.pkl", "relations.csv"])
    assert (source_dir / "embeddings.pkl").read_bytes() == b"downloaded"
    assert usable == {"args.csv", "embeddings.pkl", "relations.csv"}


def test_ensure_source_artifacts_excludes_files_that_could_not_be_fetched(monkeypatch, tmp_path):
    """取得に失敗した成果物と、取得しても 0 バイトの成果物は、使えるものに含めない"""
    from src.services import report_duplicate

    monkeypatch.setattr(report_duplicate.settings, "REPORT_DIR", tmp_path)
    source_dir = tmp_path / SOURCE_SLUG
    source_dir.mkdir()
    (source_dir / "args.csv").write_text("arg-id,argument\n", encoding="utf-8")

    sync_service = MagicMock()

    def download(slug, names):
        # embeddings.pkl は取れず、relations.csv は空のものしか無かった
        (tmp_path / slug / "relations.csv").write_bytes(b"")
        return False

    sync_service.download_report_artifacts.side_effect = download
    monkeypatch.setattr(report_duplicate, "ReportSyncService", lambda: sync_service)

    usable = report_duplicate._ensure_source_artifacts(SOURCE_SLUG, ("args.csv", "embeddings.pkl", "relations.csv"))

    assert usable == {"args.csv"}


def test_duplicate_with_reuse_recomputes_embedding_when_source_embeddings_are_empty(reuse_env):
    """複製元の embeddings.pkl が 0 バイトで取り直せない場合は、コピーせずに embedding からやり直させる"""
    from src.services import report_duplicate

    source_config_path = _create_source_report("hierarchical")
    _run_analysis_core(reuse_env, source_config_path)
    (reuse_env.reports / SOURCE_SLUG / "embeddings.pkl").write_bytes(b"")
    report_duplicate.ReportSyncService.return_value.download_report_artifacts.return_value = False

    new_config_path = _duplicate_with_reuse(reuse_env)

    assert not (reuse_env.reports / NEW_SLUG / "embeddings.pkl").exists()
    assert (reuse_env.reports / NEW_SLUG / "args.csv").exists()
    plan = _plan(reuse_env, new_config_path)
    # 抽出は再利用し、embedding とその下流をやり直す
    assert [step for step, decision in plan.items() if decision["run"]] == [
        "embedding",
        "hierarchical_clustering",
        "hierarchical_initial_labelling",
        "hierarchical_merge_labelling",
        "hierarchical_overview",
        "hierarchical_aggregation",
    ]
