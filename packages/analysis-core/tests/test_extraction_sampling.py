"""分析する回答を無作為に選ぶ設定 extraction.sample_seed (#221)。"""

import importlib
import json
import logging

import polars as pl
import pytest

from analysis_core.orchestrator import PipelineOrchestrator
from analysis_core.steps.extraction import select_comments
from analysis_core.steps.hierarchical_aggregation import create_custom_intro, write_comments_without_opinions

extraction = importlib.import_module("analysis_core.steps.extraction")


def _comments(n):
    return pl.DataFrame({"comment-id": [f"{i:05}" for i in range(n)], "comment-body": [f"意見{i}" for i in range(n)]})


def _ids(comments):
    return comments["comment-id"].to_list()


def test_without_seed_takes_the_first_comments():
    assert _ids(select_comments(_comments(10), 3)) == ["00000", "00001", "00002"]


def test_seed_selects_reproducibly_in_input_order():
    comments = _comments(1000)
    picked = _ids(select_comments(comments, 100, 42))

    assert len(set(picked)) == 100
    assert picked == sorted(picked)
    assert picked == _ids(select_comments(comments, 100, 42))
    assert picked != _ids(select_comments(comments, 100, 43))
    # 先頭に偏らない（無作為なら前半は平均 50 件・標準偏差 5 程度）
    assert 25 < sum(comment_id < "00500" for comment_id in picked) < 75


def test_selection_ignores_row_order_and_grows_with_limit():
    comments = _comments(1000)
    picked = set(_ids(select_comments(comments, 100, 42)))

    assert set(_ids(select_comments(comments.reverse(), 100, 42))) == picked
    assert picked < set(_ids(select_comments(comments, 300, 42)))


@pytest.mark.parametrize("limit", [10, 1000])
def test_all_comments_are_kept_when_limit_is_large_enough(limit):
    assert _ids(select_comments(_comments(10), limit, 42)) == _ids(_comments(10))


def _write_input(tmp_path, n=20):
    """空の回答を 1 件含む入力を書き、設定を返す。"""
    inputs, outputs = tmp_path / "inputs", tmp_path / "outputs"
    inputs.mkdir()
    (outputs / "report").mkdir(parents=True)
    rows = "".join(f"{i:03},意見{i}\n" for i in range(n))
    (inputs / "input.csv").write_text("comment-id,comment-body\nempty,\n" + rows, encoding="utf-8")
    return {
        "input": "input",
        "output_dir": "report",
        "provider": "local",
        "model": "m",
        "intro": "はじめに",
        "_input_base_dir": str(inputs),
        "_output_base_dir": str(outputs),
        "extraction": {"model": "m", "prompt": "p", "workers": 2, "limit": 5, "sample_seed": 42, "properties": []},
    }


def test_sampled_run_reports_the_same_comments_everywhere(tmp_path, monkeypatch, caplog):
    """抽出した回答と、調査概要の件数・外れた回答の理由がそろう。"""
    config = _write_input(tmp_path)
    report = tmp_path / "outputs" / "report"
    all_ids = [f"{i:03}" for i in range(20)]
    no_opinion = []

    def request(**kwargs):
        text = kwargs["messages"][-1]["content"]
        # 選ばれた回答のうち 1 件は、意見が取り出されなかったことにする
        if text == f"意見{int(no_opinion[0])}":
            return '{"extractedOpinionList": []}', 1, 1, 2
        return json.dumps({"extractedOpinionList": [text]}), 1, 1, 2

    comments = pl.read_csv(tmp_path / "inputs" / "input.csv", infer_schema_length=0)
    picked = _ids(select_comments(extraction.filter_empty_comments(comments), 5, 42))
    # 先頭 5 件より後ろを選ぶ。先頭から数える判定だと「件数の上限」と誤るもの
    no_opinion.append(picked[-1])
    assert picked[-1] > "005"
    monkeypatch.setattr(extraction, "request_to_chat_ai", request)
    monkeypatch.setattr(extraction, "update_progress", lambda *args, **kwargs: None)
    with caplog.at_level(logging.WARNING):
        extraction.extraction(config)

    assert "空でない回答 20件のうち、無作為に選んだ 5件だけ" in caplog.text
    assert "sample_seed=42" in caplog.text
    relations = pl.read_csv(report / "relations.csv", infer_schema_length=0)
    assert _ids(relations) == picked[:-1]
    assert pl.read_csv(report / "args.csv")["arg-id"].to_list() == [f"A{comment_id}_0" for comment_id in picked[:-1]]

    intro = create_custom_intro(config)
    assert "データの件数は5件" in intro
    assert intro.endswith("これは、空でない回答20件から無作為に選んだ5件だけの結果です。\n")

    write_comments_without_opinions(comments, relations, config)
    rows = pl.read_csv(report / "comments_without_opinions.csv", infer_schema_length=0)
    reasons = dict(zip(rows["comment-id"], rows["reason"], strict=True))
    assert reasons.pop("empty") == "本文が空"
    assert reasons.pop(picked[-1]) == "要確認：意見が取り出されなかった"
    assert reasons == {i: "件数の上限により対象外" for i in all_ids if i not in picked}


@pytest.mark.parametrize(
    ("limit", "seed", "note"),
    [
        (5, None, "これは、空でない回答20件の先頭5件だけの結果です。"),
        # 空の回答があるだけでは、一部とは言わない
        (20, None, None),
        (20, 42, None),
    ],
)
def test_intro_says_partial_only_when_it_is(tmp_path, limit, seed, note):
    config = _write_input(tmp_path)
    config["extraction"].update(limit=limit, sample_seed=seed)
    (tmp_path / "outputs" / "report" / "args.csv").write_text("arg-id,argument\nA000_0,x\n", encoding="utf-8")

    intro = create_custom_intro(config)

    if note:
        assert note in intro
    else:
        assert "だけの結果です" not in intro


@pytest.mark.parametrize("entrypoint", ["from_config", "from_dict"])
@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"sample_seed": -1}, "sample_seed"),
        ({"sample_seed": 1.5}, "sample_seed"),
        ({"sample_seed": "42"}, "sample_seed"),
        ({"sample_seed": True}, "sample_seed"),
        ({"sample_seed": 2**32}, "sample_seed"),
        ({"sample_seed": 1, "limit": 0}, "limit"),
        ({"sample_seed": 1, "limit": "10"}, "limit"),
        ({"sample_seed": 1, "limit": None}, "limit"),
    ],
)
def test_invalid_settings_stop_at_startup(tmp_path, entrypoint, options, message):
    config = {"input": "input", "question": "q", "provider": "local", "name": "report", "extraction": options}
    with pytest.raises(ValueError, match=f"extraction.{message} must be"):
        if entrypoint == "from_dict":
            PipelineOrchestrator.from_dict(config, output_base_dir=tmp_path)
        else:
            path = tmp_path / "report.json"
            path.write_text(json.dumps(config))
            PipelineOrchestrator.from_config(path, output_base_dir=tmp_path)
