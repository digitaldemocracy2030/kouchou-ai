"""投票で確かめたい文の候補を書き出す CLI のテスト。LLM は差し替え、外部は呼ばない。"""

import csv
import json

import pytest

from analysis_core import vote_candidates as vc


def make_result(tmp_path, texts=None):
    texts = texts or {
        "g1": ["道路を広げてほしい", "渋滞を減らしてほしい"],
        "g2": ["公園を増やしてほしい", "=木を切らないでほしい"],
    }
    clusters = [{"level": 0, "id": "0", "label": "全体"}] + [{"level": 1, "id": g, "label": f"{g}の話"} for g in texts]
    arguments = [
        {"arg_id": f"{g}_{i}", "comment_id": f"{g}-c{i}", "argument": text, "cluster_ids": ["0", g]}
        for g, items in texts.items()
        for i, text in enumerate(items)
    ]
    path = tmp_path / "hierarchical_result.json"
    config = {"provider": "openai", "model": "m", "question": "街をどうしたいか"}
    path.write_text(json.dumps({"clusters": clusters, "arguments": arguments, "config": config}), encoding="utf-8")
    return path


def draft(kind, statement, *claims):
    return {"kind": kind, "statement": statement, "claims": [{"claim": c, "opinions": n} for c, n in claims]}


class FakeLLM:
    """スキーマの名前ごとに決めた応答を返す。値が関数なら本文を渡して呼ぶ。"""

    def __init__(self, **replies):
        self.replies = {
            "group_candidates": {"picks": [1, 2], "drafts": []},
            "bridge_candidates": {"drafts": []},
            "duplicates": {"groups": []},
            **replies,
        }
        self.calls = []

    def __call__(self, messages, schema):
        name, body = schema["json_schema"]["name"], messages[1]["content"]
        self.calls.append((name, body))
        reply = self.replies[name]
        return json.dumps(reply(body) if callable(reply) else reply, ensure_ascii=False)


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def run(tmp_path, llm, *extra, texts=None):
    source = make_result(tmp_path, texts)
    code = vc.main(["--result", str(source), "--output-dir", str(tmp_path / "out"), *extra], request=llm)
    if code:
        return code, None, None
    return code, rows(tmp_path / "out" / vc.REVIEW_FILENAME), rows(tmp_path / "out" / vc.POLIS_FILENAME)


def test_opinions_are_used_verbatim_and_polis_file_hides_origin(tmp_path):
    before = make_result(tmp_path).read_bytes()
    code, review, polis = run(tmp_path, FakeLLM())

    assert code == 0
    assert {r["comment_text"] for r in polis} == {
        "道路を広げてほしい",
        "渋滞を減らしてほしい",
        "公園を増やしてほしい",
        "=木を切らないでほしい",
    }
    # Polis が受け取る見出しはこの 2 つだけ。由来は投票者に伝わらないよう確認用の CSV にだけ書く
    assert list(polis[0]) == ["comment_text", "original_id"]
    assert {r["id"] for r in review} == {r["original_id"] for r in polis}
    by_text = {r["statement"]: r for r in review}
    assert by_text["道路を広げてほしい"]["source_arg_ids"] == "g1_0"
    assert by_text["道路を広げてほしい"]["source_comment_ids"] == "g1-c0"
    assert "'=木を切らないでほしい" in by_text  # 確認用は表計算ソフトで開くので、数式にさせない
    assert (tmp_path / "hierarchical_result.json").read_bytes() == before


def test_claims_without_support_are_reported_as_added(tmp_path):
    written = draft(
        "tradeoff",
        "道路を広げるためなら、駐車場が減ってもよい",
        ("道路を広げる", [1]),
        ("駐車場が減ってもよい", []),
        ("渋滞は駐車場のせいだ", [2]),
        ("無い番号だけを挙げた主張", [99]),
    )

    def check(body):
        assert "駐車場が減ってもよい" not in body  # 根拠が無い主張は聞くまでもない
        return {"checks": [{"number": 1, "supported": True}, {"number": 2, "supported": False}]}

    llm = FakeLLM(
        group_candidates=lambda body: {"picks": [1], "drafts": [written] if "g1の話" in body else []},
        claim_check=check,
    )
    _, review, _ = run(tmp_path, llm)

    row = next(r for r in review if r["origin"] == "llm")
    assert row["source_arg_ids"] == "g1_0"
    assert row["added_claims"] == "駐車場が減ってもよい / 渋滞は駐車場のせいだ / 無い番号だけを挙げた主張"
    assert row["unconfirmed_arg_ids"] == "g1_1"


def test_unusable_drafts_are_dropped_and_counted(tmp_path, capsys):
    unsplit = draft("tradeoff", "道路のためなら駐車場が減ってもよい", ("道路のためなら駐車場が減ってもよい", []))
    question = draft("summary", "道路を広げるべきか？", ("道路を広げる", []))
    usable = draft("tradeoff", "道路のためなら税が増えてもよい", ("道路を広げる", []), ("税が増えてもよい", []))
    llm = FakeLLM(group_candidates={"picks": [1], "drafts": [unsplit, question, usable]})
    _, review, _ = run(tmp_path, llm, texts={"g1": ["道路を広げて"]})
    assert [r["statement"] for r in review if r["origin"] == "llm"] == ["道路のためなら税が増えてもよい"]
    assert "決まりに合わず除いた文 2" in capsys.readouterr().out


def test_similar_llm_statement_is_excluded_but_stays_in_review(tmp_path):
    written = draft("summary", "道路を広くすべきだ", ("道路を広くすべきだ", [1]))

    def duplicates(body):
        lines = dict(line.split(". ", 1)[::-1] for line in body.splitlines())
        return {"groups": [[int(lines["道路を広くすべきだ"]), int(lines["道路を広げてほしい"])]]}

    llm = FakeLLM(
        group_candidates=lambda body: {"picks": [1], "drafts": [written] if "g1の話" in body else []},
        claim_check={"checks": [{"number": 1, "supported": True}]},
        duplicates=duplicates,
    )
    _, review, polis = run(tmp_path, llm)

    by_text = {r["statement"]: r for r in review}
    assert by_text["道路を広くすべきだ"]["similar_to"] == by_text["道路を広げてほしい"]["id"]
    assert "道路を広くすべきだ" not in {r["comment_text"] for r in polis}
    assert "道路を広げてほしい" in {r["comment_text"] for r in polis}


def test_similar_opinions_are_marked_but_never_dropped(tmp_path):
    _, review, polis = run(tmp_path, FakeLLM(duplicates={"groups": [[1, 2]]}))
    assert sum(bool(r["similar_to"]) for r in review) == 1
    assert len(polis) == 4


def test_bridge_cites_opinions_from_both_groups(tmp_path):
    bridge = draft("bridge", "広げた道路の脇に木を植える", ("道路を広げる", [1]), ("公園を増やす", [3]))
    llm = FakeLLM(
        bridge_candidates={"drafts": [bridge]},
        claim_check={"checks": [{"number": 1, "supported": True}, {"number": 2, "supported": True}]},
    )
    _, review, _ = run(tmp_path, llm)
    row = next(r for r in review if r["kind"] == "bridge")
    assert row["groups"] == "g1の話 / g2の話"
    assert row["added_claims"] == ""


def test_limits_are_enforced_even_if_llm_ignores_them(tmp_path):
    long = "長" * 140
    texts = {"g1": [long, "短い意見", "別の意見", "三つ目"]}
    drafts = [
        draft("summary", long, ("a", [])),
        draft("summary", "一つ目", ("b", [])),
        draft("summary", "二つ目", ("c", [])),
    ]
    llm = FakeLLM(group_candidates={"picks": [1, 2, 2, 77, 3, 4], "drafts": drafts})
    _, review, _ = run(tmp_path, llm, "--picks", "2", texts=texts)
    assert {r["statement"] for r in review} == {"短い意見", "別の意見", "一つ目"}


def test_unreadable_reply_is_retried_then_nothing_is_written(tmp_path, capsys):
    replies = iter([{"picks": "x"}, {"picks": [1], "drafts": []}, {"picks": [1], "drafts": []}])
    code, review, _ = run(tmp_path, FakeLLM(group_candidates=lambda body: next(replies)), "--workers", "1")
    assert code == 0 and len(review) == 2

    for path in (tmp_path / "out").iterdir():
        path.unlink()
    llm = FakeLLM(group_candidates=lambda body: {"picks": [1], "drafts": []} if "g1の話" in body else {"bad": body})
    code, _, _ = run(tmp_path, llm)
    assert code == 1
    assert list((tmp_path / "out").iterdir()) == []
    assert "公園を増やしてほしい" not in capsys.readouterr().err


def test_sampling_is_reported_and_dry_run_calls_no_llm(tmp_path, capsys):
    llm = FakeLLM(group_candidates={"picks": [1], "drafts": []})
    run(tmp_path, llm, "--max-opinions", "1")
    assert "意見 2 件中 1 件を参照" in capsys.readouterr().out

    llm = FakeLLM()
    code = vc.main(["--result", str(make_result(tmp_path)), "--dry-run"], request=llm)
    assert code == 0 and llm.calls == []


@pytest.mark.parametrize("extra", [["--level", "9"], ["--result", "missing.json"]])
def test_bad_input_is_an_error(tmp_path, extra):
    assert vc.main(["--result", str(make_result(tmp_path)), *extra], request=FakeLLM()) == 1
