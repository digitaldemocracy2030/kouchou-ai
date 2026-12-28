"""設定ファイルに書いた抽出の設定が、どの起動経路でも抽出の処理まで届くことを確かめる。

プラグインを直接呼ぶテストでは、起動からプラグインまでの間の渡し漏れに気づけない。
"""

import importlib
import json

import pytest

from analysis_core.core.orchestration import get_specs_path_for_mode, load_specs
from analysis_core.orchestrator import PipelineOrchestrator

# 廃止済み。設定に残っていても、抽出には渡さない
REMOVED_OPTIONS = {"categories", "category_batch_size"}

# どれも既定値と違う値にする（同じだと、届いていなくても通ってしまう）
SETTINGS = {
    "limit": 7,
    "workers": 2,
    "timeout_seconds": 77,
    "sample_seed": 42,
    "properties": ["age"],
    "prompt": "custom prompt",
    "model": "custom-model",
}


def _run_extraction(tmp_path, monkeypatch, mode, entrypoint, settings):
    """実際の起動経路で抽出だけを動かし、抽出の処理が受け取った設定を返す。"""
    inputs, outputs = tmp_path / "inputs", tmp_path / "outputs"
    inputs.mkdir()
    outputs.mkdir()
    (inputs / "input.csv").write_text("comment-id,comment-body,age\nc1,opinion,20\n")
    config = {
        "name": "report",
        "input": "input",
        "question": "q",
        "provider": "local",
        "model": "m",
        "analysis_mode": mode,
        "extraction": settings,
    }
    seen = []
    monkeypatch.setattr(
        importlib.import_module("analysis_core.steps.extraction"),
        "extraction",
        lambda received: seen.append(received["extraction"]),
    )
    if entrypoint == "from_config":
        path = tmp_path / "report.json"
        path.write_text(json.dumps(config))
        orchestrator = PipelineOrchestrator.from_config(
            path, only="extraction", output_base_dir=outputs, input_base_dir=inputs
        )
    else:
        config["plan"] = [
            {"step": spec["step"], "run": spec["step"] == "extraction"}
            for spec in load_specs(get_specs_path_for_mode(mode))
        ]
        if entrypoint == "from_dict":
            orchestrator = PipelineOrchestrator.from_dict(config, output_base_dir=outputs, input_base_dir=inputs)
        else:
            (outputs / "report").mkdir()
            config["output_dir"] = "report"
            config["plan"] = [{"step": "extraction", "run": True}]
            orchestrator = PipelineOrchestrator(config, output_base_dir=outputs, input_base_dir=inputs)
    orchestrator.run_default()
    assert len(seen) == 1
    return seen[0]


@pytest.mark.parametrize("mode", ["hierarchical", "llm_grouping"])
@pytest.mark.parametrize("entrypoint", ["from_config", "from_dict"])
def test_every_extraction_option_reaches_the_step(tmp_path, monkeypatch, mode, entrypoint):
    spec = next(s for s in load_specs(get_specs_path_for_mode(mode)) if s["step"] == "extraction")
    # 設定項目を足した人が、ここにも値を足して届くことを確かめるようにする
    assert set(spec["options"]) - REMOVED_OPTIONS <= set(SETTINGS)

    received = _run_extraction(tmp_path, monkeypatch, mode, entrypoint, dict(SETTINGS))

    assert {key: received.get(key) for key in SETTINGS} == SETTINGS


@pytest.mark.parametrize("mode", ["hierarchical", "llm_grouping"])
@pytest.mark.parametrize("entrypoint", ["from_config", "from_dict", "constructor"])
def test_missing_optional_settings_still_run_with_the_defaults(tmp_path, monkeypatch, mode, entrypoint):
    settings = {key: value for key, value in SETTINGS.items() if key not in ("timeout_seconds", "sample_seed")}

    received = _run_extraction(tmp_path, monkeypatch, mode, entrypoint, settings)

    assert received["timeout_seconds"] is None
    assert received["sample_seed"] is None
