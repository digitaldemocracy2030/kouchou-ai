"""元コメント本文（comments）は enable_original_comments を明示した時だけ公開 JSON に入る。

入力 CSV には引用・再頒布が許されないコメントが混ざりうるため、既定では件数（comment_num）だけを出す。
"""

import importlib
import json
import logging

import polars as pl
import pytest

from analysis_core.steps.hierarchical_aggregation import hierarchical_aggregation

# analysis_core.steps の属性は、読み込みの順番によって関数にもモジュールにもなる
extraction_step = importlib.import_module("analysis_core.steps.extraction")


def _write_report(
    tmp_path,
    comments_csv: str,
    args: list[tuple[str, str]],
    relations: list[tuple[str, str]],
):
    inputs = tmp_path / "inputs"
    report = tmp_path / "outputs" / "report"
    inputs.mkdir(parents=True)
    report.mkdir(parents=True)
    (inputs / "input.csv").write_text(comments_csv, encoding="utf-8")
    # 抽出ステップと同じく、入力 CSV の属性列は args.csv に書かない
    pl.DataFrame({"arg-id": [a for a, _ in args], "argument": [t for _, t in args]}).write_csv(report / "args.csv")
    (report / "relations.csv").write_text(
        "arg-id,comment-id\n" + "".join(f"{a},{c}\n" for a, c in relations), encoding="utf-8"
    )
    pl.DataFrame(
        {
            "arg-id": [a for a, _ in args],
            "argument": [t for _, t in args],
            "x": [float(i) for i in range(len(args))],
            "y": [float(i) for i in range(len(args))],
            "cluster-level-1-id": ["1_0"] * len(args),
        }
    ).write_csv(report / "hierarchical_clusters.csv")
    pl.DataFrame(
        {
            "level": [1],
            "id": ["1_0"],
            "label": ["label"],
            "description": ["desc"],
            "value": [len(args)],
            "parent": ["0"],
            "density_rank_percentile": [0.5],
        }
    ).write_csv(report / "hierarchical_merge_labels.csv")
    (report / "hierarchical_overview.txt").write_text("overview", encoding="utf-8")
    config = {
        "input": "input",
        "output_dir": "report",
        "_input_base_dir": str(inputs),
        "_output_base_dir": str(tmp_path / "outputs"),
        "intro": "intro",
        "is_pubcom": False,
        "enable_source_link": False,
        "extraction": {"limit": 1000, "categories": {}},
        "hierarchical_aggregation": {"hide_original_comments_where": {}},
    }
    return report, config


def _run(report, config):
    assert hierarchical_aggregation(config) is True
    return json.loads((report / "hierarchical_result.json").read_text(encoding="utf-8"))


COMMENTS = "comment-id,comment-body,age\n001,first body,20s\n002,second body,30s\n003,no argument,40s\n"
ARGS = [("A001_0", "first"), ("A002_0", "second")]
RELATIONS = [("A001_0", "001"), ("A002_0", "002")]


def test_comments_stay_empty_by_default(tmp_path):
    report, config = _write_report(tmp_path, COMMENTS, ARGS, RELATIONS)
    result = _run(report, config)
    assert result["comments"] == {}
    assert result["comment_num"] == 3
    assert "first body" not in json.dumps(result, ensure_ascii=False)


def test_comments_are_published_only_when_enabled(tmp_path):
    report, config = _write_report(tmp_path, COMMENTS, ARGS, RELATIONS)
    config["enable_original_comments"] = True
    result = _run(report, config)
    # 先頭ゼロの ID をそのまま key にし、意見に紐づいたコメントだけを入れる
    assert result["comments"] == {"001": {"comment": "first body"}, "002": {"comment": "second body"}}
    assert result["config"]["enable_original_comments"] is True
    assert result["comment_num"] == 3


def test_hidden_property_comments_are_not_published(tmp_path):
    report, config = _write_report(tmp_path, COMMENTS, ARGS, RELATIONS)
    config["enable_original_comments"] = True
    config["hierarchical_aggregation"]["hide_original_comments_where"] = {"age": ["30s"]}
    result = _run(report, config)
    assert result["comments"] == {"001": {"comment": "first body"}}


@pytest.mark.parametrize(
    ("hidden", "published"),
    [
        ([0, 999], ["003", "004"]),  # 設定ファイルに数値で書いても、CSV の値と一致させる
        (["0", "999"], ["003", "004"]),
        (0, ["002", "003", "004"]),  # リストにし忘れた値
        ([""], ["001", "002", "003"]),  # 空欄
    ],
)
def test_hidden_values_match_the_csv_text(tmp_path, hidden, published):
    comments = "comment-id,comment-body,age\n001,a,0\n002,b,999\n003,c,30\n004,d,\n"
    ids = ["001", "002", "003", "004"]
    report, config = _write_report(tmp_path, comments, [(f"A{i}_0", i) for i in ids], [(f"A{i}_0", i) for i in ids])
    config["enable_original_comments"] = True
    config["hierarchical_aggregation"]["hide_original_comments_where"] = {"age": hidden}
    result = _run(report, config)
    assert sorted(result["comments"]) == published
    # 隠すのは本文だけ。意見は残り、どの意見が当たるかは属性表から分からない
    assert len(result["arguments"]) == 4
    assert result["propertyMap"] == {}


@pytest.mark.parametrize(
    ("cell", "hidden", "is_hidden"),
    [
        ("10.0", 10, True),  # 空欄のある整数列を pandas で書き出した形
        ("10", 10.0, True),
        ("10.0", 10.0, True),
        ("007", 7, True),
        (" 10", 10, True),
        ("True", True, True),
        ("100", 10, False),
        ("9007199254740993", 9007199254740992, False),  # 桁の多い ID を丸めて同じとみなさない
        ("nan", 10, False),
        ("007", "7", False),  # 文字列で書いた値は完全一致
        ("1", True, False),
    ],
)
def test_hidden_numbers_match_by_value_and_strings_match_exactly(tmp_path, caplog, cell, hidden, is_hidden):
    comments = f'comment-id,comment-body,code\n1,secret,"{cell}"\n2,open,other\n'
    report, config = _write_report(tmp_path, comments, [("A1_0", "a"), ("A2_0", "b")], [("A1_0", "1"), ("A2_0", "2")])
    config["enable_original_comments"] = True
    config["hierarchical_aggregation"]["hide_original_comments_where"] = {"code": [hidden]}
    with caplog.at_level(logging.WARNING):
        result = _run(report, config)
    assert ("1" not in result["comments"]) is is_hidden
    assert "2" in result["comments"]
    # 何にも当たらない値は、黙って公開せずに知らせる
    assert ("1 件もありません" in caplog.text) is not is_hidden


def test_unknown_hidden_column_fails_instead_of_publishing(tmp_path):
    report, config = _write_report(tmp_path, COMMENTS, ARGS, RELATIONS)
    config["enable_original_comments"] = True
    config["hierarchical_aggregation"]["hide_original_comments_where"] = {"agee": ["30s"]}
    with pytest.raises(ValueError, match="agee"):
        hierarchical_aggregation(config)
    assert not (report / "hierarchical_result.json").exists()


def test_hidden_property_works_with_the_args_written_by_extraction(tmp_path, monkeypatch):
    """抽出が実際に書いた args.csv / relations.csv を集計に渡す（手で作った args.csv では列の食い違いに気づけない）"""
    report, config = _write_report(tmp_path, COMMENTS, ARGS, RELATIONS)
    config |= {"provider": "openai", "enable_original_comments": True}
    config["extraction"] |= {"model": "m", "prompt": "p", "workers": 1, "properties": ["age"]}
    config["hierarchical_aggregation"]["hide_original_comments_where"] = {"age": ["30s"]}
    monkeypatch.setattr(extraction_step, "update_progress", lambda *args, **kwargs: None)
    monkeypatch.setattr(extraction_step, "extract_batch", lambda *args, **kwargs: [["first"], ["second"], []])

    for name in ("args.csv", "relations.csv"):
        (report / name).unlink()  # 抽出が書かなければ集計が失敗するようにする
    extraction_step.extraction(config)
    result = _run(report, config)

    assert result["comments"] == {"001": {"comment": "first body"}}
    assert [argument["arg_id"] for argument in result["arguments"]] == ["A001_0", "A002_0"]
