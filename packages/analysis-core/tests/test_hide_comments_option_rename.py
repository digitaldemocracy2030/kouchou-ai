"""hidden_properties を hide_original_comments_where に改名した後も、旧名の設定・記録・結果が同じ意味で使えること（#1180）。"""

import json

import pytest

from analysis_core.config import rename_old_aggregation_options
from analysis_core.core.orchestration import decide_what_to_run, get_specs_path_for_mode, initialization, load_specs
from analysis_core.orchestrator import PipelineOrchestrator
from analysis_core.public_result import build_public_result
from analysis_core.steps.hierarchical_aggregation import hierarchical_aggregation
from tests.test_aggregation_original_comments import _write_report
from tests.test_rerun_decisions import _completed_status, _touch_artifacts

NEW, OLD = "hide_original_comments_where", "hidden_properties"
HIDDEN = {"age": [30]}


def _initialize(tmp_path, aggregation, mode="hierarchical"):
    path = tmp_path / "job.json"
    path.write_text(
        json.dumps(
            {
                "input": "comments",
                "question": "Q?",
                "provider": "local",
                "analysis_mode": mode,
                "hierarchical_aggregation": aggregation,
            }
        ),
        encoding="utf-8",
    )
    return initialization(
        config_path=path,
        skip_interaction=True,
        persist_status=False,
        output_base_dir=tmp_path / "outputs",
        input_base_dir=tmp_path / "inputs",
    )


@pytest.mark.parametrize("mode", ["hierarchical", "llm_grouping"])
@pytest.mark.parametrize(
    "aggregation",
    [{NEW: HIDDEN}, {OLD: HIDDEN}, {NEW: HIDDEN, OLD: HIDDEN}, {NEW: HIDDEN, OLD: {}}, {NEW: {}, OLD: HIDDEN}],
)
def test_both_names_give_the_same_config(tmp_path, aggregation, mode):
    section = _initialize(tmp_path, aggregation, mode)["hierarchical_aggregation"]
    assert section[NEW] == HIDDEN
    assert OLD not in section


@pytest.mark.parametrize(("new", "old"), [([30], [40]), ([1], [True])])
def test_conflicting_names_are_rejected_before_the_run(tmp_path, new, old):
    with pytest.raises(ValueError, match=f"{NEW}.*{OLD}"):
        _initialize(tmp_path, {NEW: {"age": new}, OLD: {"age": old}})


def test_renaming_does_not_change_the_callers_dict():
    section = {OLD: HIDDEN, "sampling_num": 5}
    assert rename_old_aggregation_options(section) == {NEW: HIDDEN, "sampling_num": 5}
    assert section == {OLD: HIDDEN, "sampling_num": 5}


def test_from_dict_accepts_the_old_name(tmp_path):
    config = {
        "input": "comments",
        "question": "Q?",
        "provider": "local",
        "is_embedded_at_local": True,
        "hierarchical_aggregation": {OLD: HIDDEN},
    }
    section = PipelineOrchestrator.from_dict(config, "job", tmp_path).config["hierarchical_aggregation"]
    assert section[NEW] == HIDDEN
    assert OLD not in section


@pytest.mark.parametrize("name", [NEW, OLD])
@pytest.mark.parametrize("through_workflow", [False, True])
def test_aggregation_hides_the_body_with_either_name(tmp_path, name, through_workflow):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,age\n1,secret,30\n2,open,40\n",
        [("A1_0", "a"), ("A2_0", "b")],
        [("A1_0", "1"), ("A2_0", "2")],
    )
    config["enable_original_comments"] = True
    config["hierarchical_aggregation"] = {name: HIDDEN}
    if through_workflow:
        specs = load_specs(get_specs_path_for_mode("hierarchical"))
        config["plan"] = [{"step": s["step"], "run": s["step"] == "hierarchical_aggregation"} for s in specs]
        result = PipelineOrchestrator(config).run_default()
        assert result.success, result.error
    else:
        hierarchical_aggregation(config)
    recorded = json.loads((report / "hierarchical_result.json").read_text(encoding="utf-8"))["config"]
    assert recorded["hierarchical_aggregation"][NEW] == HIDDEN
    assert OLD not in recorded["hierarchical_aggregation"]
    for filename in ("hierarchical_result.json", "public_result.json"):
        assert set(json.loads((report / filename).read_text(encoding="utf-8"))["comments"]) == {"2"}


@pytest.mark.parametrize(("recorded", "reruns"), [(HIDDEN, False), ({"age": [40]}, True), ({}, True)])
def test_a_report_recorded_with_the_old_name_reruns_only_when_the_values_changed(tmp_path, recorded, reruns):
    specs = load_specs(get_specs_path_for_mode("hierarchical"))
    config = _initialize(tmp_path, {NEW: HIDDEN})
    previous = _completed_status(config, specs)
    record = next(job for job in previous["completed_jobs"] if job["step"] == "hierarchical_aggregation")
    record["params"] = {key: value for key, value in record["params"].items() if key != NEW} | {OLD: recorded}
    _touch_artifacts(tmp_path, config, specs)

    plan = decide_what_to_run({**config, "previous": previous}, previous, specs, tmp_path / "outputs")

    assert next(step for step in plan if step["step"] == "hierarchical_aggregation")["run"] is reruns


@pytest.mark.parametrize("recorded_name", [NEW, OLD])
@pytest.mark.parametrize(
    ("before", "after", "reruns"),
    [(True, 1, True), (1, True, True), (False, 0, True), (1, 1, False), (True, True, False)],
)
def test_switching_between_boolean_and_number_reruns(tmp_path, recorded_name, before, after, reruns):
    """true は CSV の "true"、1 は "1" に当たる別の条件なので、書き換えたら集計をやり直して新しい条件で隠す。"""
    specs = load_specs(get_specs_path_for_mode("hierarchical"))
    config = _initialize(tmp_path, {NEW: {"flag": [after]}})
    previous = _completed_status(config, specs)
    record = next(job for job in previous["completed_jobs"] if job["step"] == "hierarchical_aggregation")
    del record["params"][NEW]
    record["params"][recorded_name] = {"flag": [before]}
    _touch_artifacts(tmp_path, config, specs)

    plan = decide_what_to_run({**config, "previous": previous}, previous, specs, tmp_path / "outputs")

    assert next(step for step in plan if step["step"] == "hierarchical_aggregation")["run"] is reruns


@pytest.mark.parametrize(
    "section", [{NEW: {"source": ["x"]}}, {OLD: {"source": ["x"]}}, {NEW: {}, OLD: {"source": ["x"]}}]
)
def test_public_result_drops_the_hidden_column_of_existing_reports(section):
    """改名前に作った結果ファイルを公開するときも、隠すと指定した列を外す。"""
    result = {
        "propertyMap": {"source": {"A1_0": "x"}, "region": {"A1_0": "東京"}},
        "config": {"hierarchical_aggregation": section},
    }
    public = build_public_result(result)
    assert public["propertyMap"] == {"region": {"A1_0": "東京"}}
    assert OLD not in json.dumps(public) and NEW not in json.dumps(public)
