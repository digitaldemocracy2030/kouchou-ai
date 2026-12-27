"""同じ comment-id の行があると、後の行が前の行を上書きし、前の回答が黙って分析から消えていた（#1350）。"""

import importlib
import json

import pytest

from analysis_core.__main__ import main
from analysis_core.core.orchestration import validate_input_file

extraction_step = importlib.import_module("analysis_core.steps.extraction")

DUPLICATED = "comment-id,comment-body\n1,first\n1,second\n2,third\n"


def _write_input(tmp_path, text):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "comments.csv").write_text(text, encoding="utf-8")
    return inputs


@pytest.mark.parametrize("plan", [None, [], [{"step": "extraction", "run": True}]])
def test_duplicates_are_rejected_when_extraction_runs(tmp_path, plan):
    inputs = _write_input(tmp_path, DUPLICATED)
    with pytest.raises(RuntimeError, match="1 種類。例: 1"):
        validate_input_file({"input": "comments"}, inputs, plan)


def test_reaggregation_of_an_existing_report_is_not_blocked(tmp_path):
    inputs = _write_input(tmp_path, DUPLICATED)
    plan = [{"step": "extraction", "run": False}, {"step": "hierarchical_aggregation", "run": True}]
    assert validate_input_file({"input": "comments"}, inputs, plan) == inputs / "comments.csv"


def test_blank_ids_are_reported_and_ids_are_compared_as_text(tmp_path):
    inputs = _write_input(tmp_path, "comment-id,comment-body\n,a\n,b\n")
    with pytest.raises(RuntimeError, match="（空欄）"):
        validate_input_file({"input": "comments"}, inputs)
    # "001" と "1" は別の ID
    (inputs / "comments.csv").write_text("comment-id,comment-body\n001,a\n1,b\n", encoding="utf-8")
    validate_input_file({"input": "comments"}, inputs)


def test_extraction_step_itself_stops_before_calling_the_llm(tmp_path, monkeypatch):
    """CLI の事前検査を通らない呼び方（Python から直接）でも、回答を失わない。"""
    inputs = _write_input(tmp_path, DUPLICATED)
    called = []
    monkeypatch.setattr(extraction_step, "extract_batch", lambda *args, **kwargs: called.append(args))
    config = {
        "output_dir": "report",
        "input": "comments",
        "provider": "openai",
        "_input_base_dir": str(inputs),
        "_output_base_dir": str(tmp_path / "outputs"),
        "extraction": {"model": "m", "prompt": "p", "workers": 1, "limit": 10, "properties": []},
    }
    with pytest.raises(RuntimeError, match="comment-id"):
        extraction_step.extraction(config)
    assert called == []


def test_cli_dry_run_reports_duplicates(tmp_path, capsys, monkeypatch):
    inputs = _write_input(tmp_path, DUPLICATED)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"input": "comments", "question": "Q?", "provider": "local"}), encoding="utf-8")
    argv = ["--config", str(config), "--dry-run", "--input-dir", str(inputs), "--output-dir", str(tmp_path / "outputs")]
    monkeypatch.setattr("sys.argv", ["kouchou-analyze", *argv])
    code = main()
    captured = capsys.readouterr()
    assert code != 0
    assert "同じ値の行が複数あります" in captured.out + captured.err
