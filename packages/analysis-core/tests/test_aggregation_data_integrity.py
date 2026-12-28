"""Aggregation must keep comment attribution intact (comment-id types, duplicates, stale files, counts)."""

import importlib
import json

import polars as pl
import pytest

aggregation = importlib.import_module("analysis_core.steps.hierarchical_aggregation")


def _write_report(tmp_path, comments: str, args: list[tuple[str, str]], relations: list[tuple[str, str]]):
    inputs = tmp_path / "inputs"
    report = tmp_path / "outputs" / "report"
    inputs.mkdir(parents=True)
    report.mkdir(parents=True)
    (inputs / "input.csv").write_text(comments, encoding="utf-8")
    pl.DataFrame({"arg-id": [a for a, _ in args], "argument": [t for _, t in args]}).write_csv(report / "args.csv")
    # Written as text so that zero-padded ids stay exactly as extraction writes them.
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
        "enable_source_link": True,
        "extraction": {"limit": 1000, "categories": {}},
        "hierarchical_aggregation": {"hide_original_comments_where": {}},
    }
    return report, config


def _run(report, config):
    assert aggregation.hierarchical_aggregation(config) is True
    return json.loads((report / "hierarchical_result.json").read_text(encoding="utf-8"))


def test_zero_padded_comment_ids_keep_attributes_and_url(tmp_path):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,url,attribute_age\n001,first,https://example.com/1,20s\n002,second,https://example.com/2,30s\n",
        [("A001_0", "first"), ("A002_0", "second")],
        [("A001_0", "001"), ("A002_0", "002")],
    )
    result = _run(report, config)
    arguments = {arg["arg_id"]: arg for arg in result["arguments"]}
    assert arguments["A001_0"]["comment_id"] == "001"
    assert arguments["A001_0"]["attributes"] == {"age": "20s"}
    assert arguments["A001_0"]["url"] == "https://example.com/1"
    assert arguments["A002_0"]["comment_id"] == "002"
    assert arguments["A002_0"]["attributes"] == {"age": "30s"}


def test_empty_description_rewritten_by_csv_module_stays_empty(tmp_path):
    # 管理画面のラベル編集（csv.DictWriter）で書き直すと、空の description は引用符なしの空欄になる
    report, config = _write_report(tmp_path, "comment-id,comment-body\n1,body\n", [("A1_0", "body")], [("A1_0", "1")])
    (report / "hierarchical_merge_labels.csv").write_text(
        "level,id,label,description,value,parent,density_rank_percentile\n1,1_0,交通,,1,0,0.5\n", encoding="utf-8"
    )
    result = _run(report, config)
    cluster = next(c for c in result["clusters"] if c["id"] == "1_0")
    assert cluster["label"] == "交通"
    assert cluster["takeaway"] == ""


def test_identical_opinions_from_different_comments_keep_each_respondent(tmp_path, monkeypatch):
    extraction = importlib.import_module("analysis_core.steps.extraction")
    inputs = tmp_path / "inputs"
    report = tmp_path / "outputs" / "report"
    inputs.mkdir()
    report.mkdir(parents=True)
    (inputs / "input.csv").write_text(
        "comment-id,comment-body,attribute_age\nc1,賛成です,20s\nc2,賛成です。,30s\n", encoding="utf-8"
    )
    config = {
        "input": "input",
        "output_dir": "report",
        "provider": "openai",
        "_input_base_dir": str(inputs),
        "_output_base_dir": str(tmp_path / "outputs"),
        "extraction": {"model": "m", "prompt": "p", "workers": 2, "limit": 10, "properties": []},
    }
    monkeypatch.setattr(extraction, "update_progress", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        extraction, "request_to_chat_ai", lambda **kwargs: ('{"extractedOpinionList": ["賛成"]}', 1, 1, 2)
    )
    extraction.extraction(config)

    args = pl.read_csv(report / "args.csv", infer_schema_length=0)
    relations = pl.read_csv(report / "relations.csv", infer_schema_length=0)
    assert sorted(args["arg-id"].to_list()) == ["Ac1_0", "Ac2_0"]
    assert dict(zip(relations["arg-id"], relations["comment-id"], strict=True)) == {"Ac1_0": "c1", "Ac2_0": "c2"}

    # Each argument now maps to exactly one respondent, so aggregation keeps both attributions.
    arg_rows = list(zip(args["arg-id"], args["argument"], strict=True))
    agg_report, agg_config = _write_report(
        tmp_path / "agg",
        "comment-id,comment-body,attribute_age\nc1,賛成です,20s\nc2,賛成です。,30s\n",
        arg_rows,
        list(zip(relations["arg-id"], relations["comment-id"], strict=True)),
    )
    result = _run(agg_report, agg_config)
    ages = {arg["comment_id"]: arg["attributes"]["age"] for arg in result["arguments"]}
    assert ages == {"c1": "20s", "c2": "30s"}


def _write_classifications(report):
    pl.DataFrame({"arg-id": ["A1_0"], "hate_or_insult": ["yes"]}).write_csv(report / "opinion_classifications.csv")


def test_stale_opinion_classifications_are_ignored_when_disabled(tmp_path):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,attribute_hate_or_insult\n1,body,original\n",
        [("A1_0", "body")],
        [("A1_0", "1")],
    )
    _write_classifications(report)  # left over from an earlier run with the step enabled
    config["opinion_classification"] = {"enabled": False}
    result = _run(report, config)
    assert result["arguments"][0]["attributes"] == {"hate_or_insult": "original"}

    del config["opinion_classification"]
    result = _run(report, config)
    assert result["arguments"][0]["attributes"] == {"hate_or_insult": "original"}


def test_opinion_classifications_are_merged_when_enabled(tmp_path):
    report, config = _write_report(
        tmp_path, "comment-id,comment-body,attribute_age\n1,body,20s\n", [("A1_0", "body")], [("A1_0", "1")]
    )
    _write_classifications(report)
    config["opinion_classification"] = {"enabled": True}
    result = _run(report, config)
    assert result["arguments"][0]["attributes"] == {"age": "20s", "hate_or_insult": "yes"}


def test_aggregation_rejects_enabled_default_label_collision(tmp_path):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,attribute_hate_or_insult\n1,body,original\n",
        [("A1_0", "body")],
        [("A1_0", "1")],
    )
    config["opinion_classification"] = {"enabled": True}
    with pytest.raises(RuntimeError, match="attribute_hate_or_insult.*opinion_classification"):
        _run(report, config)
    assert not (report / "hierarchical_result.json").exists()


def test_aggregation_rejects_cached_label_collision_and_keeps_previous_report(tmp_path):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,attribute_hate_or_insult\n1,body,original\n",
        [("A1_0", "body")],
        [("A1_0", "1")],
    )
    result = _run(report, config)
    _write_classifications(report)
    config["opinion_classification"] = {"enabled": True, "labels": ["policy_proposal"]}

    with pytest.raises(RuntimeError, match="attribute_hate_or_insult.*opinion_classification"):
        _run(report, config)
    assert json.loads((report / "hierarchical_result.json").read_text(encoding="utf-8")) == result


def test_stale_opinion_scores_are_ignored_when_disabled(tmp_path):
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,attribute_stance_score,attribute_novelty_score\n1,body,0.9,0.1\n",
        [("A1_0", "body")],
        [("A1_0", "1")],
    )
    (report / "opinion_stances.csv").write_text("arg-id,stance_score\nA1_0,0.5\n", encoding="utf-8")
    (report / "opinion_novelty.csv").write_text("arg-id,novelty_score\nA1_0,0.9\n", encoding="utf-8")
    result = _run(report, config)
    assert result["arguments"][0]["attributes"] == {"stance_score": "0.9", "novelty_score": "0.1"}


def test_opinion_scores_are_merged_as_numbers_when_enabled(tmp_path):
    report, config = _write_report(
        tmp_path, "comment-id,comment-body,attribute_age\n1,body,20s\n", [("A1_0", "body")], [("A1_0", "1")]
    )
    (report / "opinion_stances.csv").write_text("arg-id,stance_score\nA1_0,-0.5\n", encoding="utf-8")
    (report / "opinion_novelty.csv").write_text("arg-id,novelty_score\nA1_0,0.9\n", encoding="utf-8")
    config["opinion_stance"] = {"enabled": True}
    config["opinion_novelty"] = {"enabled": True}
    result = _run(report, config)
    assert result["arguments"][0]["attributes"] == {"age": "20s", "stance_score": -0.5, "novelty_score": 0.9}
    # 結果 JSON の config に秘密やランタイムキーが増えていない
    assert set(result["config"]["opinion_stance"]) == {"enabled"}


def test_failed_classification_fails_the_workflow_when_enabled(tmp_path):
    from analysis_core.compat import normalize_config
    from analysis_core.plugin import PluginRegistry, StepContext, StepOutputs, step_plugin
    from analysis_core.workflow import WorkflowEngine
    from analysis_core.workflows.hierarchical_default import create_hierarchical_workflow

    workflow = create_hierarchical_workflow(include_visualization=False)
    registry = PluginRegistry()
    registry.register_builtin_plugins()
    calls = []

    def make_plugin(step_id, plugin_id):
        @step_plugin(id=plugin_id, version="1.0.0")
        def plugin(ctx, inputs, config):
            calls.append(step_id)
            if step_id == "opinion_classification":
                raise RuntimeError("classification failed")
            return StepOutputs()

        return plugin

    for step in workflow.steps:
        registry.register_or_replace(make_plugin(step.id, step.plugin))
    engine = WorkflowEngine(registry=registry)
    assert engine.registry is registry

    ctx = StepContext(output_dir=tmp_path, input_dir=tmp_path, dataset="report", provider="openai", model="m")
    config = normalize_config({"model": "m"}, include_source_code=False)
    config["opinion_classification"]["enabled"] = True
    result = engine.run(workflow, config, ctx)
    assert result.success is False
    assert "aggregation" not in calls

    calls.clear()
    config["opinion_classification"]["enabled"] = False
    result = engine.run(workflow, config, ctx)
    assert result.success is True
    assert "opinion_classification" not in calls
    assert "aggregation" in calls


def test_custom_intro_counts_comments_after_empty_filter_and_limit(tmp_path):
    comments = "comment-id,comment-body\n1,first\n2,\n3,   \n4,second\n5,third\n"
    report, config = _write_report(tmp_path, comments, [("A1_0", "first")], [("A1_0", "1")])
    result = _run(report, config)
    assert "分析対象となったデータの件数は3件" in result["config"]["intro"]

    config["extraction"]["limit"] = 2
    result = _run(report, config)
    assert "分析対象となったデータの件数は2件" in result["config"]["intro"]


def test_same_opinion_repeated_within_one_comment_writes_one_relation(tmp_path, monkeypatch):
    extraction = importlib.import_module("analysis_core.steps.extraction")
    inputs = tmp_path / "inputs"
    report = tmp_path / "outputs" / "report"
    inputs.mkdir()
    report.mkdir(parents=True)
    (inputs / "input.csv").write_text("comment-id,comment-body\nc1,長い回答\n", encoding="utf-8")
    config = {
        "input": "input",
        "output_dir": "report",
        "provider": "openai",
        "_input_base_dir": str(inputs),
        "_output_base_dir": str(tmp_path / "outputs"),
        "extraction": {"model": "m", "prompt": "p", "workers": 1, "limit": 10, "properties": []},
    }
    monkeypatch.setattr(extraction, "update_progress", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        extraction,
        "request_to_chat_ai",
        lambda **kwargs: ('{"extractedOpinionList": ["Xしてほしい", "Xしてほしい", "Yしてほしい"]}', 1, 1, 2),
    )
    extraction.extraction(config)

    args = pl.read_csv(report / "args.csv", infer_schema_length=0)
    relations = pl.read_csv(report / "relations.csv", infer_schema_length=0)
    assert args["arg-id"].to_list() == ["Ac1_0", "Ac1_2"]
    assert list(zip(relations["arg-id"], relations["comment-id"], strict=True)) == [("Ac1_0", "c1"), ("Ac1_2", "c1")]


def test_duplicated_relation_rows_do_not_duplicate_comment_csv(tmp_path):
    # 修正前の extraction が書いた relations.csv には同じ行が重複していることがある
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body\nc1,長い回答\n",
        [("Ac1_0", "Xしてほしい"), ("Ac1_2", "Yしてほしい")],
        [("Ac1_0", "c1"), ("Ac1_0", "c1"), ("Ac1_2", "c1")],
    )
    config["is_pubcom"] = True
    result = _run(report, config)
    assert len(result["arguments"]) == 2

    rows = pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0)
    assert rows["arg_id"].to_list() == ["Ac1_0", "Ac1_2"]


def test_comment_csv_does_not_start_cells_with_spreadsheet_formulas(tmp_path):
    """パブコメ用 CSV（管理画面から Excel 用にもダウンロードされる）で、回答者が書いた値を数式として残さない。

    = + - @ タブ CR で始まるセルは表計算ソフトが数式として扱うので、先頭に ' を付けて文字列にする。
    """
    report, config = _write_report(
        tmp_path,
        'comment-id,comment-body,attribute_地域\nc1,"=HYPERLINK(""https://example.invalid/"",""x"")",@SUM(1)\n'
        'c2,ふつうの意見,東京\nc3,-2+3+cmd|\' /C calc\'!A0,"\tタブ始まり"\nc4,"\r=CR始まり",-1\n'
        "-5,+81 で始まる電話番号のような値,+81\n",
        [
            ("Ac1_0", "+リンクを見て"),
            ("Ac2_0", "ふつうの意見"),
            ("Ac3_0", "意見3"),
            ("Ac4_0", "意見4"),
            ("A-5_0", "-0.5"),
        ],
        [("Ac1_0", "c1"), ("Ac2_0", "c2"), ("Ac3_0", "c3"), ("Ac4_0", "c4"), ("A-5_0", "-5")],
    )
    config["is_pubcom"] = True
    _run(report, config)

    rows = {
        r["comment-id"]: r
        for r in pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0).iter_rows(named=True)
    }
    first = rows["c1"]
    assert first["original-comment"] == '\'=HYPERLINK("https://example.invalid/","x")'
    assert first["argument"] == "'+リンクを見て"
    assert first["attribute_地域"] == "'@SUM(1)"
    # - ・タブ・CR で始まる値も文字列にする
    assert rows["c3"]["original-comment"] == "'-2+3+cmd|' /C calc'!A0"
    assert rows["c3"]["attribute_地域"] == "'\tタブ始まり"
    assert rows["c4"]["original-comment"] == "'\r=CR始まり"
    # 数式でない値はそのまま
    second = rows["c2"]
    assert second["original-comment"] == "ふつうの意見"
    assert second["attribute_地域"] == "東京"
    # ただの数（ID・属性・意見）は数式にならないので書き換えない
    assert rows["c4"]["attribute_地域"] == "-1"
    assert rows["-5"]["attribute_地域"] == "+81"
    assert rows["-5"]["argument"] == "-0.5"


def test_comment_csv_neutralizes_every_string_column(tmp_path):
    """出典の url・source・カテゴリ名・コメント ID も、本文と同じく数式のまま残さない。

    記号だけの値（無回答の「-」など）は式になりえないので、そのまま残す。
    """
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,source,url,attribute_回答\n"
        'c1,本文1,@cmd,"=HYPERLINK(""https://example.invalid/"",""x"")",-\n'
        "@c2,本文2,ふつうの出典,https://example.org/2,+\n"
        "c3,本文3,-,https://example.org/3,--\n",
        [("Ac1_0", "意見1"), ("A@c2_0", "意見2"), ("Ac3_0", "=")],
        [("Ac1_0", "c1"), ("A@c2_0", "@c2"), ("Ac3_0", "c3")],
    )
    pl.DataFrame(
        {
            "level": [1],
            "id": ["1_0"],
            "label": ["=1+1"],
            "description": ["desc"],
            "value": [3],
            "parent": ["0"],
            "density_rank_percentile": [0.5],
        }
    ).write_csv(report / "hierarchical_merge_labels.csv")
    config["is_pubcom"] = True
    _run(report, config)

    csv = pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0)
    rows = {r["arg_id"]: r for r in csv.iter_rows(named=True)}
    assert rows["Ac1_0"]["source"] == "'@cmd"
    assert rows["Ac1_0"]["url"] == '\'=HYPERLINK("https://example.invalid/","x")'
    assert rows["Ac1_0"]["category"] == "'=1+1"
    assert rows["A@c2_0"]["comment-id"] == "'@c2"
    assert rows["A@c2_0"]["arg_id"] == "A@c2_0"
    # 式になりえない値はそのまま
    assert rows["Ac1_0"]["attribute_回答"] == "-"
    assert rows["A@c2_0"]["attribute_回答"] == "+"
    assert rows["Ac3_0"]["attribute_回答"] == "--"
    assert rows["Ac3_0"]["source"] == "-"
    assert rows["Ac3_0"]["argument"] == "="
    assert rows["A@c2_0"]["source"] == "ふつうの出典"
    assert rows["A@c2_0"]["url"] == "https://example.org/2"
    assert rows["Ac1_0"]["category_id"] == "1_0"


def test_comment_csv_neutralizes_full_width_and_line_feed_starts(tmp_path):
    """全角の ＝ ＋ － ＠ と改行で始まる値も、表計算ソフトの数式の始まりとして扱う（OWASP の一覧）。"""
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,attribute_回答\n"
        "c1,＝SUM(1),＋\n"
        "c2,－全角マイナスで始まる,－\n"
        "c3,＠市役所,＠担当\n"
        'c4,"\n=改行始まり",ふつう\n',
        [("Ac1_0", "a"), ("Ac2_0", "b"), ("Ac3_0", "c"), ("Ac4_0", "d")],
        [("Ac1_0", "c1"), ("Ac2_0", "c2"), ("Ac3_0", "c3"), ("Ac4_0", "c4")],
    )
    config["is_pubcom"] = True
    _run(report, config)

    rows = {
        r["comment-id"]: r
        for r in pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0).iter_rows(named=True)
    }
    assert rows["c1"]["original-comment"] == "'＝SUM(1)"
    assert rows["c2"]["original-comment"] == "'－全角マイナスで始まる"
    assert rows["c3"]["original-comment"] == "'＠市役所"
    assert rows["c3"]["attribute_回答"] == "'＠担当"
    assert rows["c4"]["original-comment"] == "'\n=改行始まり"
    # 記号だけの値（全角の無回答など）はそのまま
    assert rows["c1"]["attribute_回答"] == "＋"
    assert rows["c2"]["attribute_回答"] == "－"


def test_comment_csv_judges_multiline_values_as_a_whole(tmp_path):
    """複数行の値は値全体で判定する。1 行目がただの数・記号だけでも、2 行目以降があれば先頭に ' を付ける。"""
    report, config = _write_report(
        tmp_path,
        'comment-id,comment-body,attribute_回答\nc1,"-1\n=SUM(1)","+81\n@SUM(1)"\nc2,"-\n=SUM(1)","ふつう\n=二行目"\n',
        [("Ac1_0", "a"), ("Ac2_0", "b")],
        [("Ac1_0", "c1"), ("Ac2_0", "c2")],
    )
    config["is_pubcom"] = True
    _run(report, config)

    rows = {
        r["comment-id"]: r
        for r in pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0).iter_rows(named=True)
    }
    assert rows["c1"]["original-comment"] == "'-1\n=SUM(1)"
    assert rows["c1"]["attribute_回答"] == "'+81\n@SUM(1)"
    assert rows["c2"]["original-comment"] == "'-\n=SUM(1)"
    # 先頭が数式の始まりの文字でなければ、2 行目以降はそのまま
    assert rows["c2"]["attribute_回答"] == "ふつう\n=二行目"


NEEDS_CHECK = "要確認：意見が取り出されなかった"


def _comments_without_opinions(report) -> pl.DataFrame:
    return pl.read_csv(report / "comments_without_opinions.csv", infer_schema_length=0)


def test_comments_without_opinions_are_listed_with_reasons(tmp_path, monkeypatch, caplog):
    """意見の無い回答を、入力順に理由つきで残す。抽出から通し、除外の記録が別の config の集計まで届くことも見る。"""
    from analysis_core.services.llm import LLMSafetyBlockError

    extraction = importlib.import_module("analysis_core.steps.extraction")
    report, config = _write_report(
        tmp_path,
        "comment-id,comment-body,source,url,attribute_地域,memo\n"
        "001,検討されているか。,窓口,https://example.org/1,東京,非公開メモ\n"
        "002,意見あり,,,,\n"
        '003,"  ",,,,\n'
        "1,止められた原文,,,,\n"
        "004,=1+1 は何か,,,@大阪,\n"
        "005,上限の後,,,,\n"
        "006,,,,,\n",
        [("A002_0", "意見あり")],
        [],
    )
    config["is_pubcom"] = True
    config["extraction"]["limit"] = 4

    def request(**kwargs):
        text = kwargs["messages"][-1]["content"]
        if text == "止められた原文":
            raise LLMSafetyBlockError("blocked")
        return json.dumps({"extractedOpinionList": [text] if text == "意見あり" else []}), 1, 1, 2

    monkeypatch.setattr(extraction, "update_progress", lambda *args, **kwargs: None)
    monkeypatch.setattr(extraction, "request_to_chat_ai", request)
    # ワークフローでは、抽出と集計は別々に作った config を受け取る
    extraction.extraction(
        {
            **config,
            "provider": "openai",
            "extraction": {"model": "m", "prompt": "p", "workers": 1, "limit": 4, "properties": []},
        }
    )
    caplog.clear()
    with caplog.at_level("WARNING"):
        result = _run(report, config)

    rows = _comments_without_opinions(report)
    assert rows.columns == ["comment-id", "original-comment", "reason", "source", "url", "attribute_地域"]
    assert list(zip(rows["comment-id"], rows["reason"], strict=True)) == [
        ("001", NEEDS_CHECK),
        ("003", "本文が空"),
        ("1", "コンテンツフィルタにより除外"),
        ("004", NEEDS_CHECK),
        ("005", "件数の上限により対象外"),
        ("006", "本文が空"),
    ]
    assert rows.row(0) == ("001", "検討されているか。", NEEDS_CHECK, "窓口", "https://example.org/1", "東京")
    # 数式として扱われる値は、final_result_with_comments.csv と同じく文字列にする
    assert rows["original-comment"][3] == "'=1+1 は何か"
    assert rows["attribute_地域"][3] == "'@大阪"
    # 件数だけを知らせ、原文はログに出さない
    assert "2件" in caplog.text and "comments_without_opinions.csv" in caplog.text
    assert "検討されているか" not in caplog.text

    # 既存の出力には、意見のある回答だけが従来どおり載る
    final = pl.read_csv(report / "final_result_with_comments.csv", infer_schema_length=0)
    assert final["comment-id"].to_list() == ["002"]
    assert "止められた原文" not in json.dumps(result, ensure_ascii=False)

    # 診断ファイルを消してから集計だけをやり直すと、除外の理由は分からなくなり「要確認」に入る
    (tmp_path / "diagnostics" / "report-extraction.jsonl").unlink()
    _run(report, config)
    assert _comments_without_opinions(report)["reason"][2] == NEEDS_CHECK


def test_comments_without_opinions_has_only_header_when_nothing_is_missing(tmp_path, caplog):
    report, config = _write_report(
        tmp_path, "comment-id,comment-body\nc1,意見\n", [("Ac1_0", "意見")], [("Ac1_0", "c1")]
    )
    config["is_pubcom"] = True
    (report / "comments_without_opinions.csv").write_text("前回の結果\n", encoding="utf-8")
    with caplog.at_level("WARNING"):
        _run(report, config)
    assert (report / "comments_without_opinions.csv").read_text(encoding="utf-8") == (
        "comment-id,original-comment,reason\n"
    )
    assert "comments_without_opinions.csv" not in caplog.text


def test_comments_without_opinions_is_not_written_unless_pubcom(tmp_path):
    report, config = _write_report(
        tmp_path, "comment-id,comment-body\nc1,意見\nc2,質問\n", [("Ac1_0", "意見")], [("Ac1_0", "c1")]
    )
    _run(report, config)
    assert not (report / "comments_without_opinions.csv").exists()


@pytest.mark.parametrize("value", ["-1e-05", "+1E+5", "-2.5e3", "-.5", "+.25", "-1.", "+1.", "-1.e5"])
def test_plain_numbers_with_exponent_or_leading_dot_stay_unchanged(value):
    """指数表記や、整数部・小数部を省いた小数（-1e-05・-.5・-1. など）も、ただの数なので書き換えない。"""
    df = pl.DataFrame({"v": [value]})
    assert aggregation._neutralize_spreadsheet_formulas(df)["v"].to_list() == [value]


@pytest.mark.parametrize("value", ["-1e", "-e5", "-1e5+A1", "-.5*2", "-.", "-1..5"])
def test_values_that_only_look_like_numbers_are_neutralized(value):
    """数の形に見えても、数として完結しない値は先頭に ' を付ける。"""
    df = pl.DataFrame({"v": [value]})
    assert aggregation._neutralize_spreadsheet_formulas(df)["v"].to_list() == ["'" + value]
