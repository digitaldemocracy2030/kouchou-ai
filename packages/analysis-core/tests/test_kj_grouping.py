"""Tests for decisions changing the hierarchy and for the CLI artifacts."""

import json
import pickle
import sys

import numpy as np
import pytest

from analysis_core import kj_cli
from analysis_core.__main__ import main
from analysis_core.steps.kj_grouping import Card, Evidence, MergeDecision, MergeProposal, group_cards


def test_group_is_read_as_a_whole_again_after_merging():
    cards = [Card(f"A{index}", text) for index, text in enumerate(("仕事後の申請", "夜の申請", "夜の質問窓口"))]
    embeddings = np.array([[1, 0], [1, 0.01], [1, 0.05]])
    labels_given_to_judge = []

    def judge(left, right):
        members = set(left.members + right.members)
        if len(members) == 2:
            return MergeProposal(
                decision="merge",
                label="仕事の後でも申請できる時間が必要",
                reason="夜の手続きが共通",
            ), 10
        labels_given_to_judge.extend((left.label, right.label))
        return MergeProposal(decision="keep_separate", label="", reason="質問窓口と申請できる時間は条件が違う"), 10

    result = group_cards(cards, embeddings, judge, neighbors=1, max_group_size=3, max_evaluations=20, workers=2)
    assert [result["nodes"][index]["card_ids"] for index in result["roots"]] == [["A2"], ["A0", "A1"]]
    assert "仕事の後でも申請できる時間が必要" in labels_given_to_judge
    assert [entry["status"] for entry in result["decisions"]] == ["accepted", "superseded_candidate", "keep_separate"]
    assert result["token_usage"] == 30


def test_invalid_evidence_and_evaluation_limit_leave_cards_unmerged():
    cards = [Card("A", "窓口"), Card("B", "オンライン"), Card("C", "書類")]

    def judge(left, right):
        return MergeProposal(decision="merge", label="申請を簡単にしたい", reason="共通点がある"), 1

    def reflect(left, right, provisional_label):
        return MergeDecision(
            decision="merge",
            label="手続きを簡単にしたい",
            reason="共通点がある",
            evidence=[
                Evidence(card_id="A", supports_label=False, reason="窓口の時間の話"),
                Evidence(card_id="B", supports_label=True, reason="オンライン申請の話"),
            ],
        ), 1

    result = group_cards(
        cards,
        np.ones((len(cards), 2)),
        judge,
        neighbors=2,
        max_group_size=3,
        max_evaluations=1,
        workers=1,
        reflect=reflect,
        reflect_from_size=2,
    )
    assert result["roots"] == [0, 1, 2]
    assert result["stop_reason"] == "evaluation_limit"
    assert result["decisions"][0]["status"] == "reflection_invalid_evidence"
    assert result["decisions"][0]["validation_error"] == "表札を支持しないカードがあります"


def test_provider_failure_does_not_send_remaining_candidates():
    cards = [Card("A", "窓口"), Card("B", "オンライン"), Card("C", "書類")]
    attempted = []

    def judge(left, right):
        attempted.append((left.id, right.id))
        raise OSError("provider connection failed")

    with pytest.raises(OSError, match="provider connection failed"):
        group_cards(
            cards, np.ones((len(cards), 2)), judge, neighbors=2, max_group_size=3, max_evaluations=20, workers=1
        )
    assert len(attempted) == 1


@pytest.mark.parametrize("accept", [True, False])
def test_reflection_validates_only_provisional_merges_above_threshold(accept):
    cards = [Card(f"A{index}", text) for index, text in enumerate(("夜に提出", "帰宅後に提出", "仕事後に手続き"))]
    embeddings = np.array([[1, 0], [1, 0.01], [1, 0.05]])
    reflections = []

    def judge(left, right):
        return MergeProposal(
            decision="merge",
            label="手続きの時間",
            reason="時間帯のばらつきがある",
        ), 1

    def reflect(left, right, provisional_label):
        reflections.append((left.members + right.members, provisional_label))
        if accept:
            return MergeDecision(
                decision="merge",
                label="仕事のあとに手続きを済ませたい",
                reason="仕事後の手続きが共通",
                evidence=[
                    Evidence(card_id=cards[i].id, supports_label=True, reason="夜の手続きが論点")
                    for i in left.members + right.members
                ],
            ), 10
        return MergeDecision(decision="defer", label="", reason="追加の文脈が必要", evidence=[]), 10

    result = group_cards(
        cards,
        embeddings,
        judge,
        neighbors=1,
        max_group_size=3,
        max_evaluations=20,
        workers=2,
        reflect=reflect,
        reflect_from_size=3,
    )
    assert len(reflections) == result["reflection_count"] == 1
    assert sorted(reflections[0][0]) == [0, 1, 2]
    assert reflections[0][1] == "手続きの時間"
    assert result["token_usage"] == 13
    assert result["reflection_token_usage"] == 10
    if accept:
        assert result["nodes"][result["roots"][0]]["label"] == "仕事のあとに手続きを済ませたい"
        assert result["decisions"][-1]["status"] == "accepted"
    else:
        assert len(result["roots"]) == 2
        assert result["decisions"][-1]["status"] == "reflection_rejected"


def test_cli_reuses_artifacts_and_writes_model_decision(tmp_path, monkeypatch):
    (tmp_path / "args.csv").write_text("arg-id,argument\n01,仕事後の申請\n02,夜の申請\n", encoding="utf-8")
    (tmp_path / "embeddings.pkl").write_bytes(
        pickle.dumps(
            [
                {"arg-id": "02", "embedding": [1.0, 0.0]},
                {"arg-id": "01", "embedding": [1.0, 0.0]},
            ]
        )
    )
    calls = []

    def request(messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        cards = [card for group in payload["groups"] for card in group["cards"]]
        calls.append((kwargs["model"], kwargs["local_reasoning_effort"], payload.get("provisional_label")))
        response = {"decision": "merge", "label": "夜にも申請できるようにしたい", "reason": "両方が時間帯を挙げている"}
        if kwargs["json_schema"] == MergeDecision:
            response["evidence"] = [
                {"card_id": card["id"], "supports_label": True, "reason": "夜の手続きが論点"} for card in cards
            ]
        decision = kwargs["json_schema"].model_validate(response)
        return decision.model_dump_json(), 20, 10, 30

    monkeypatch.setattr(kj_cli, "request_to_chat_ai", request)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "kouchou-analyze",
            "kj-group",
            "--from-run",
            str(tmp_path),
            "--model",
            "test-model",
            "--reflection-model",
            "other-model",
            "--reflect-from-size",
            "2",
        ],
    )
    monkeypatch.setenv("LOCAL_LLM_REASONING_EFFORT", "high")
    assert main() == 0
    artifact = tmp_path / "kj_groups.json"
    result = json.loads(artifact.read_text(encoding="utf-8"))
    assert result["settings"]["merge_effort"] == "none"
    assert result["settings"]["reflection_effort"] == "high"
    assert result["nodes"][result["roots"][0]]["card_ids"] == ["01", "02"]
    assert result["cards"][0]["text"] == "仕事後の申請"
    assert result["token_usage"] == 60
    assert main() == 1
    assert calls == [("test-model", "none", None), ("other-model", "high", "夜にも申請できるようにしたい")]
    assert json.loads(artifact.read_text(encoding="utf-8")) == result
