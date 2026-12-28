"""設定 purpose で、パブコメ用の抽出に切り替わることを確かめる (#1302)。"""

import importlib
import json

import pytest

from analysis_core.__main__ import main
from analysis_core.core import initialization
from analysis_core.core.orchestration import get_specs_path_for_mode, load_specs, snapshot_global_params
from analysis_core.orchestrator import PipelineOrchestrator
from analysis_core.prompts import EXTRACTION_PROMPT, PUBLIC_COMMENT_EXTRACTION_PROMPT
from analysis_core.public_result import build_public_result

NOT_USED = "public_comment extraction prompt is not used"
MODES = ["hierarchical", "llm_grouping"]


def _config(mode="hierarchical", **overrides):
    return {"input": "input", "question": "q", "provider": "local", "analysis_mode": mode, **overrides}


def _resolve(tmp_path, entrypoint, config):
    """起動経路ごとの、既定値を補った後の設定を返す。"""
    if entrypoint == "from_dict":
        return PipelineOrchestrator.from_dict(
            {**config, "name": "report"}, output_base_dir=tmp_path, input_base_dir=tmp_path
        ).config
    path = tmp_path / "report.json"
    path.write_text(json.dumps(config))
    return PipelineOrchestrator.from_config(path, output_base_dir=tmp_path, input_base_dir=tmp_path).config


@pytest.fixture(params=["from_config", "from_dict"])
def entrypoint(request):
    return request.param


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("overrides", [{}, {"purpose": "general"}])
def test_general_keeps_current_defaults(tmp_path, entrypoint, mode, overrides):
    config = _resolve(tmp_path, entrypoint, _config(mode, **overrides))

    assert config["extraction"]["prompt"] == EXTRACTION_PROMPT
    assert not config.get("is_pubcom")
    assert config.get("purpose") == overrides.get("purpose")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("extraction", [{}, {"extraction": {"limit": 5}}])
def test_public_comment_switches_prompt_and_csv(tmp_path, entrypoint, mode, extraction):
    given = _config(mode, purpose="public_comment", **extraction)
    config = _resolve(tmp_path, entrypoint, given)

    assert config["extraction"]["prompt"] == PUBLIC_COMMENT_EXTRACTION_PROMPT
    assert config["extraction"]["limit"] == (5 if extraction else 1000)
    assert config["is_pubcom"] is True


def test_explicit_values_win(tmp_path, entrypoint, capsys):
    given = _config(purpose="public_comment", is_pubcom=False, extraction={"prompt": "mine"})
    config = _resolve(tmp_path, entrypoint, given)

    assert config["extraction"]["prompt"] == "mine"
    assert config["is_pubcom"] is False
    assert NOT_USED in capsys.readouterr().out


@pytest.mark.parametrize("value", ["pubcom", "", None, True, ["public_comment"]])
def test_unknown_purpose_is_rejected_at_startup(tmp_path, entrypoint, value):
    with pytest.raises(ValueError, match="Valid values: general, public_comment"):
        _resolve(tmp_path, entrypoint, _config(purpose=value))


@pytest.mark.parametrize("mode", MODES)
def test_cli_sends_the_public_comment_prompt_to_the_llm(tmp_path, monkeypatch, mode):
    inputs, outputs = tmp_path / "inputs", tmp_path / "outputs"
    inputs.mkdir()
    (inputs / "input.csv").write_text("comment-id,comment-body\nc1,財源はどこから出すのか。\n")
    path = tmp_path / "report.json"
    path.write_text(json.dumps(_config(mode, purpose="public_comment")))
    sent = []

    def request(**kwargs):
        sent.append(kwargs["messages"][0]["content"])
        return '{"extractedOpinionList": ["財源はどこから出すのか"]}', 2, 1, 3

    monkeypatch.setattr(importlib.import_module("analysis_core.steps.extraction"), "request_to_chat_ai", request)
    argv = ["kouchou-analyze", "--config", str(path), "--input-dir", str(inputs), "--output-dir", str(outputs)]
    monkeypatch.setattr("sys.argv", [*argv, "--only", "extraction"])

    assert main() == 0
    assert sent == [PUBLIC_COMMENT_EXTRACTION_PROMPT]
    assert "財源はどこから出すのか" in (outputs / "report" / "args.csv").read_text()


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("purpose", [None, "general", "public_comment"])
def test_rerun_only_when_the_prompt_changes(tmp_path, mode, purpose):
    """purpose の無い完了済みレポートは、public_comment を足した時だけ抽出からやり直す。"""
    specs = load_specs(get_specs_path_for_mode(mode))
    path = tmp_path / "report.json"

    def initialize(config):
        path.write_text(json.dumps(config))
        return initialization(
            path, skip_interaction=True, output_base_dir=tmp_path, input_base_dir=tmp_path, persist_status=False
        )

    before = initialize(_config(mode))
    out = tmp_path / "report"
    out.mkdir(exist_ok=True)
    for spec in specs:
        for name in [spec["filename"], *spec.get("extra_files", [])]:
            (out / name).write_text("x")
    completed = [
        {
            "step": spec["step"],
            "completed": "2026-01-01T00:00:00",
            "params": before[spec["step"]],
            "global_params": snapshot_global_params(before),
        }
        for spec in specs
    ]
    (out / "hierarchical_status.json").write_text(json.dumps({"status": "completed", "completed_jobs": completed}))

    plan = initialize(_config(mode, **({"purpose": purpose} if purpose else {})))["plan"]
    runs = {step["step"]: step["run"] for step in plan}

    assert runs["extraction"] is (purpose == "public_comment")
    assert runs["hierarchical_aggregation"] is (purpose == "public_comment")


def test_purpose_is_not_published():
    result = {"config": {"question": "q", "purpose": "public_comment"}}

    assert "purpose" not in json.dumps(build_public_result(result))
