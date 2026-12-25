"""ConfigRepository のテスト。設定の読み込み・書き換えを実ファイルで確かめる。"""

import json

import pytest

from src.core.exceptions import ConfigFileNotFound, ConfigJSONParseError
from src.repositories import config_repository
from src.repositories.config_repository import ConfigRepository
from src.schemas.report_config import ReportConfigUpdate

SLUG = "demo"


def _config(**extra):
    return {
        "name": SLUG,
        "input": SLUG,
        "question": "元のタイトル",
        "intro": "元の概要",
        "model": "gpt-5.6-luna",
        "provider": "openai",
        "extraction": {"prompt": "抽出", "workers": 3, "limit": 10},
        "hierarchical_clustering": {"cluster_nums": [2, 4]},
        "hierarchical_initial_labelling": {"prompt": "初期", "sampling_num": 30, "workers": 3},
        "hierarchical_merge_labelling": {"prompt": "統合", "sampling_num": 30, "workers": 3},
        "hierarchical_overview": {"prompt": "概要"},
        "hierarchical_aggregation": {"sampling_num": 30},
        **extra,
    }


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    configs, reports = tmp_path / "configs", tmp_path / "reports"
    configs.mkdir()
    (reports / SLUG).mkdir(parents=True)
    monkeypatch.setattr(config_repository.settings, "CONFIG_DIR", configs)
    monkeypatch.setattr(config_repository.settings, "REPORT_DIR", reports)
    return configs / f"{SLUG}.json", reports / SLUG / "hierarchical_result.json"


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_config_file_is_preferred_over_the_embedded_one(dirs):
    config_path, result_path = dirs
    _write(config_path, _config())
    _write(result_path, {"config": _config(question="埋め込みのタイトル")})

    config = ConfigRepository(SLUG).read_from_json()

    assert config.question == "元のタイトル"
    assert config.extraction.prompt == "抽出"
    assert config.hierarchical_clustering.cluster_nums == [2, 4]


def test_legacy_report_reads_the_config_embedded_in_the_result(dirs):
    """configs/<slug>.json の無い旧レポートは、結果ファイルに埋め込まれた設定を読む"""
    _, result_path = dirs
    _write(result_path, {"config": _config(), "overview": "x"})

    assert ConfigRepository(SLUG).read_from_json().question == "元のタイトル"


def test_missing_config_and_result_is_not_found(dirs):
    with pytest.raises(ConfigFileNotFound):
        ConfigRepository(SLUG).read_from_json()


@pytest.mark.parametrize("result", [{"overview": "config が無い"}, {"config": "文字列"}, {"config": {"question": "q"}}])
def test_unusable_embedded_config_is_a_parse_error(dirs, result):
    _, result_path = dirs
    _write(result_path, result)

    with pytest.raises(ConfigJSONParseError):
        ConfigRepository(SLUG).read_from_json()


@pytest.mark.parametrize("broken_index", [0, 1])
def test_broken_json_is_a_parse_error(dirs, broken_index):
    dirs[broken_index].write_text("{broken", encoding="utf-8")

    with pytest.raises(ConfigJSONParseError):
        ConfigRepository(SLUG).read_from_json()


def test_editing_a_legacy_report_creates_a_config_with_the_original_settings(dirs):
    config_path, result_path = dirs
    _write(result_path, {"config": _config()})

    assert ConfigRepository(SLUG).update_json(ReportConfigUpdate(question="新しいタイトル")) is True

    saved = json.loads(config_path.read_text(encoding="utf-8"))
    assert saved["question"] == "新しいタイトル"
    assert saved["intro"] == "元の概要"
    assert saved["model"] == "gpt-5.6-luna"
    assert saved["extraction"] == {"prompt": "抽出", "workers": 3, "limit": 10}
    assert saved["hierarchical_clustering"] == {"cluster_nums": [2, 4]}
    assert ConfigRepository(SLUG).read_from_json().question == "新しいタイトル"


def test_update_failure_is_reported(dirs):
    """読めない設定・書けない保存先では False を返し、保存できたように見せない"""
    config_path, result_path = dirs
    config_path.write_text("{broken", encoding="utf-8")
    assert ConfigRepository(SLUG).update_json(ReportConfigUpdate(question="新")) is False
    assert config_path.read_text(encoding="utf-8") == "{broken"

    config_path.unlink()
    config_path.parent.rmdir()
    _write(result_path, {"config": _config()})
    assert ConfigRepository(SLUG).update_json(ReportConfigUpdate(question="新")) is False
