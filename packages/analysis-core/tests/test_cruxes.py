"""争点を探す CLI のテスト。LLM は差し替え、外部は呼ばない。"""

import json
import re

import pytest

from analysis_core import cruxes as cx

# 賛成派と反対派が別のグループに分かれた結果。g2 の c4 は両方のグループに意見がある
OPINIONS = [
    ("g1", "c1", "学習は禁止すべき"),
    ("g1", "c2", "無断学習を禁止してほしい"),
    ("g1", "c3", "絵が好き"),
    ("g2", "c4", "禁止には反対"),
    ("g2", "c5", "規制に反対 <b>|"),
    ("g1", "c4", "絵も描く"),
]


def make_result(tmp_path, opinions=OPINIONS):
    ids = dict.fromkeys(g for g, _, _ in opinions)
    clusters = [{"level": 0, "id": "0", "label": "全部"}] + [{"level": 1, "id": g, "label": f"{g}の話"} for g in ids]
    arguments = [
        {"arg_id": f"A{i}", "comment_id": c, "argument": text, "cluster_ids": ["0", g]}
        for i, (g, c, text) in enumerate(opinions)
    ]
    path = tmp_path / "hierarchical_result.json"
    config = {"provider": "openai", "model": "m", "question": "AI をどう思うか"}
    path.write_text(json.dumps({"clusters": clusters, "arguments": arguments, "config": config}), encoding="utf-8")
    return path


def by_keyword(statement, texts):
    for letter, text in texts:
        if "反対" in text:
            return "disagree", letter
        if "禁止" in text:
            return "agree", letter
    return "unclear", ""


class FakeLLM:
    def __init__(self, propose=None, position=by_keyword, conflict=lambda a, b: True):
        self.propose = propose or (
            lambda body: (
                [{"statement": "無断学習を禁止すべきだ", "agree": [1], "disagree": [2, 3, 4]}] if "g2" in body else []
            )
        )
        self.position = position
        self.conflict = conflict
        self.bodies = {"cruxes": [], "positions": [], "pairs": []}

    def __call__(self, messages, schema):
        name, body = schema["json_schema"]["name"], messages[1]["content"]
        self.bodies[name].append(body)
        if name == "cruxes":
            return json.dumps({"cruxes": self.propose(body)})
        if name == "pairs":
            found = re.findall(r"組 (\d+)\nA\. (.*)\nB\. (.*)", body)
            relations = {True: "conflict", False: "compatible"}
            return json.dumps(
                {"pairs": [{"number": int(n), "relation": relations[self.conflict(a, b)]} for n, a, b in found]}
            )
        head, *blocks = re.split(r"\n\n参加者 ", body)
        answers = []
        for block in blocks:
            number, *lines = block.split("\n")
            position, letter = self.position(head, [line.split(". ", 1) for line in lines])
            answers.append({"number": int(number), "position": position, "evidence": letter})
        return json.dumps({"positions": answers})


def run(tmp_path, llm, *extra, opinions=OPINIONS):
    source = make_result(tmp_path, opinions)
    before = source.read_bytes()
    code = cx.main(["--result", str(source), "--output-dir", str(tmp_path / "out"), *extra], request=llm)
    assert source.read_bytes() == before
    if code:
        return code, None, None
    data = json.loads((tmp_path / "out" / cx.JSON_FILENAME).read_text(encoding="utf-8"))
    return code, data, (tmp_path / "out" / cx.MARKDOWN_FILENAME).read_text(encoding="utf-8")


def test_finds_conflict_between_groups_and_counts_each_person_once(tmp_path):
    code, data, markdown = run(tmp_path, FakeLLM())

    assert code == 0
    assert data["people"] == 5
    [crux] = data["cruxes"]
    assert (crux["agree"], crux["disagree"], crux["unclear"], crux["split"]) == (2, 2, 1, True)
    assert {g["label"]: (g["agree"], g["disagree"]) for g in crux["groups"]} == {"g1の話": (2, 0), "g2の話": (0, 2)}
    # 根拠は、その人の複数の意見のうち決め手になったもの
    assert {p["comment_id"]: p["opinion"] for p in crux["positions"]}["c4"] == "禁止には反対"
    assert "賛成 2 人、反対 2 人、はっきりしない 1 人" in markdown
    assert "<b>" not in markdown


def test_overall_scope_shows_opinions_from_every_group(tmp_path):
    llm = FakeLLM()
    run(tmp_path, llm)
    assert len(llm.bodies["cruxes"]) == 3  # 2 グループと全体
    assert any("［g1の話］" in body and "［g2の話］" in body for body in llm.bodies["cruxes"])


def test_person_whose_reading_changes_is_not_counted(tmp_path):
    seen, calls_until_change = [], 3  # 例の読み直し、1 回目、2 回目の順に呼ばれる

    def position(statement, texts):
        if any("規制に反対" in text for _, text in texts):
            seen.append(1)
            return ("agree" if len(seen) == calls_until_change else "disagree"), "a"
        return by_keyword(statement, texts)

    _, data, _ = run(tmp_path, FakeLLM(position=position))
    [crux] = data["cruxes"]
    assert (crux["agree"], crux["disagree"], crux["unstable"], crux["unclear"]) == (2, 1, 1, 2)
    assert crux["split"] is False


def test_one_sided_candidate_is_reported_but_not_as_crux(tmp_path):
    opinions = [("g1", f"c{i}", "禁止すべき") for i in range(5)]
    llm = FakeLLM(propose=lambda body: [{"statement": "禁止すべきだ", "agree": [1], "disagree": [2]}])
    _, data, markdown = run(tmp_path, llm, opinions=opinions)
    [crux] = data["cruxes"]
    assert (crux["split"], crux["judged"], crux["agree"], crux["disagree"], crux["unclear"]) == (False, 2, 2, 0, 0)
    assert "見つかりませんでした" in markdown
    assert "全員の立場は調べていません" in markdown
    # 例に挙がった 2 人だけを読み取り、残りには呼び出しを使わない
    assert len(llm.bodies["positions"]) == 1


def test_candidate_without_both_sides_is_not_judged(tmp_path):
    llm = FakeLLM(propose=lambda body: [{"statement": "禁止すべきだ", "agree": [1], "disagree": [99]}])
    code, data, _ = run(tmp_path, llm)
    assert (code, data["cruxes"], llm.bodies["positions"]) == (0, [], [])


def test_reversed_statement_is_marked_similar(tmp_path):
    def position(statement, texts):
        position, letter = by_keyword(statement, texts)
        flip = {"agree": "disagree", "disagree": "agree", "unclear": "unclear"}
        return (flip[position] if "認める" in statement else position), letter

    def propose(body):
        return [{"statement": s, "agree": [1, 2, 3], "disagree": [4, 5]} for s in ("禁止すべきだ", "認めるべきだ")]

    _, data, markdown = run(tmp_path, FakeLLM(propose, position))
    first, second = data["cruxes"]
    assert (first["similar_to"], second["similar_to"]) == ("", first["id"])
    assert markdown.count("\n## ") == 1


@pytest.mark.parametrize("size", [1, 2, 100])
def test_everyone_is_judged_whatever_the_batch_size(tmp_path, size):
    _, data, _ = run(tmp_path, FakeLLM(), "--batch-size", str(size))
    assert (data["cruxes"][0]["agree"], data["cruxes"][0]["disagree"]) == (2, 2)


def test_missing_person_in_response_fails_without_output(tmp_path, capsys):
    llm = FakeLLM()

    def broken(messages, schema):
        if schema["json_schema"]["name"] == "positions":
            return json.dumps({"positions": []})
        return llm(messages, schema)

    code, _, _ = run(tmp_path, broken)
    assert code == 1
    assert not (tmp_path / "out").exists()
    assert "Error" in capsys.readouterr().err


def test_dry_run_does_not_call_llm(tmp_path, capsys):
    def fail(messages, schema):
        raise AssertionError("LLM を呼んではいけない")

    assert cx.main(["--result", str(make_result(tmp_path)), "--dry-run"], request=fail) == 0
    # 候補作り 3 + 範囲 3 × 候補 3 ×（例の読み直し 1 + 1 組 × 2 回 + 両立の確認 3）
    assert "最大およそ 57 回" in capsys.readouterr().out


def test_unknown_level_is_an_error(tmp_path, capsys):
    assert cx.main(["--result", str(make_result(tmp_path)), "--level", "9"], request=FakeLLM()) == 1
    assert "指定できる階層: [1]" in capsys.readouterr().err


def test_letters_are_unique_for_many_opinions():
    assert len(set(cx._letters(60))) == 60


def make_crux(name, agree, disagree):
    evidence = cx.Opinion("A", "c", "意見", "g")
    positions = {
        i: cx.Position(side, evidence) for side, ids in (("agree", agree), ("disagree", disagree)) for i in ids
    }
    return cx.Crux(name, cx.OVERALL, positions=positions, confirmed=True, id=name)


def test_lopsided_cruxes_with_different_minorities_are_not_similar():
    majority = [f"m{i}" for i in range(100)]
    first, other, same = (
        make_crux("a", majority, ["p1", "p2", "p3"]),
        make_crux("b", majority, ["q1", "q2", "q3"]),
        make_crux("c", majority, ["p1", "p2", "p3", "p4"]),
    )
    cx.mark_similar([first, other, same])
    assert (first.similar_to, other.similar_to, same.similar_to) == ("", "", "a")


def test_lopsided_crux_is_labelled_as_minority_opinion():
    lopsided, even = make_crux("偏り", [f"m{i}" for i in range(97)], ["p1", "p2", "p3"]), make_crux("半々", "ab", "cd")
    assert "少数意見" in cx.to_markdown([lopsided], 100, 2)
    assert "少数意見" not in cx.to_markdown([even], 4, 2)


def test_unreadable_evidence_is_accepted_only_when_there_is_one_opinion(tmp_path):
    def position(statement, texts):
        side, _ = by_keyword(statement, texts)
        return side, "" if side == "unclear" else texts[0][1]  # 記号でなく本文を返す

    single = [o for o in OPINIONS if o != ("g1", "c4", "絵も描く")]
    code, data, _ = run(tmp_path, FakeLLM(position=position), opinions=single)
    assert (code, data["cruxes"][0]["agree"], data["cruxes"][0]["disagree"]) == (0, 2, 2)
    # c4 は意見が 2 件あり、どちらが根拠か分からない
    assert run(tmp_path, FakeLLM(position=position))[0] == 1


def test_compatible_sides_stay_a_crux_by_default(tmp_path):
    _, data, markdown = run(tmp_path, FakeLLM(conflict=lambda a, b: False))
    [crux] = data["cruxes"]
    assert (crux["split"], crux["mostly_compatible"], crux["set_aside"]) == (True, True, False)
    assert "4 組のうち 0 組が両立しませんでした" in markdown
    assert "正面からぶつかる" not in markdown


def test_conflicting_pairs_are_shown_as_evidence(tmp_path):
    llm = FakeLLM(conflict=lambda a, b: {a, b} == {"無断学習を禁止してほしい", "禁止には反対"})
    _, _, markdown = run(tmp_path, llm)
    shown = markdown.split("**正面からぶつかる意見の組**")[1].split("**賛成と読み取った意見**")[0]
    assert "- 賛成：無断学習を禁止してほしい（c2）\n  - 反対：禁止には反対（c4）" in shown
    assert "学習は禁止すべき" not in shown


def test_compatible_crux_is_listed_separately_on_request(tmp_path):
    llm = FakeLLM(conflict=lambda a, b: False)
    _, data, markdown = run(tmp_path, llm, "--separate-compatible")
    [crux] = data["cruxes"]
    assert (crux["split"], crux["set_aside"], crux["agree"], crux["disagree"]) == (False, True, 2, 2)
    assert {(p["agree"], p["disagree"]) for p in crux["pairs"]} == {(a, d) for a in ("c1", "c2") for d in ("c4", "c5")}
    assert "見つかりませんでした" in markdown
    assert "両立する意見が多かった文" in markdown
    assert "両立しない組 0/4" in markdown
    # 争点の文を見せると、文に合わせて答えやすくなる
    assert "無断学習を禁止すべきだ" not in "".join(llm.bodies["pairs"])


@pytest.mark.parametrize(("conflicting", "split"), [(2, True), (1, False)])
def test_half_of_the_pairs_must_conflict(tmp_path, conflicting, split):
    answers = iter([True] * conflicting + [False] * (4 - conflicting))
    _, data, _ = run(tmp_path, FakeLLM(conflict=lambda a, b: next(answers)), "--separate-compatible")
    assert data["cruxes"][0]["split"] is split


def test_pairs_are_not_checked_when_the_smaller_side_is_too_small(tmp_path):
    llm = FakeLLM()
    _, data, _ = run(tmp_path, llm, "--min-side", "3")
    assert (data["cruxes"][0]["mostly_compatible"], llm.bodies["pairs"]) == (False, [])


@pytest.mark.parametrize(("agree", "disagree"), [(16, 25), (6, 4), (2, 13), (200, 9), (3, 3)])
def test_pairs_are_distinct_and_use_everyone_evenly(agree, disagree):
    pairs = cx._pick_pairs([f"a{i}" for i in range(agree)], [f"d{i}" for i in range(disagree)], 30)
    assert len(pairs) == len(set(pairs)) == min(30, agree * disagree)
    for side, size in ((0, agree), (1, disagree)):
        used = [sum(p[side] == person for p in pairs) for person in {p[side] for p in pairs}]
        assert len(used) == min(size, 30)
        assert max(used) - min(used) <= 1
