"""Bottom-up grouping of extracted opinions using a model to decide each merge."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched, chain
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True)
class Card:
    id: str
    text: str


@dataclass(frozen=True)
class Group:
    id: int
    members: tuple[int, ...]
    label: str
    children: tuple[int, int] | None = None


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card_id: str
    quote: str


class MergeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["merge", "keep_separate", "defer"]
    label: str
    reason: str
    evidence: list[Evidence]


def _nearest_card_pairs(embeddings: np.ndarray, neighbors: int) -> list[tuple[int, int, float]]:
    if not np.isfinite(embeddings).all():
        raise ValueError("埋め込みに有限でない値が含まれています")
    norms = np.linalg.norm(embeddings, axis=1)
    valid = np.flatnonzero(norms > 0)
    vectors = embeddings[valid] / norms[valid, None]
    pairs: dict[tuple[int, int], float] = {}
    neighbors = min(neighbors, len(valid) - 1)
    if neighbors < 1:
        return []

    # 行列全体を保持せず、各カードの上位近傍だけを残す。
    for index, vector in enumerate(vectors):
        similarities = vectors @ vector
        similarities[index] = -np.inf
        for other in np.argsort(-similarities, kind="stable")[:neighbors]:
            left, right = sorted((int(valid[index]), int(valid[other])))
            pairs[left, right] = float(similarities[other])
    return [(left, right, similarity) for (left, right), similarity in pairs.items()]


def _rejected_merge(decision: MergeDecision, cards: list[Card]) -> str | None:
    """Verify that every candidate card has a literal quotation in the decision."""
    quotes = {item.card_id: item.quote.strip() for item in decision.evidence}
    if not decision.label.strip() or not decision.reason.strip():
        return "統合の表札または根拠が空です"
    if len(quotes) != len(decision.evidence) or quotes.keys() != {card.id for card in cards}:
        return "各カードに一つずつ根拠が必要です"
    if any(not quotes[card.id] or quotes[card.id] not in card.text for card in cards):
        return "カードの本文に含まれない根拠があります"
    return None


def group_cards(
    cards: list[Card],
    embeddings: np.ndarray,
    judge: Callable[[Group, Group], tuple[MergeDecision, int]],
    *,
    neighbors: int,
    max_group_size: int,
    max_evaluations: int,
    workers: int,
    reflect: Callable[[Group, Group, str], tuple[MergeDecision, int]] | None = None,
    reflect_from_size: int = 4,
) -> dict:
    """Build a forest by evaluating each candidate as a whole with the model."""
    if not cards or embeddings.ndim != 2 or embeddings.shape[0] != len(cards) or embeddings.shape[1] == 0:
        raise ValueError("意見カードと埋め込みの件数が一致する空でない入力が必要です")
    if len({card.id for card in cards}) != len(cards):
        raise ValueError("arg-id はカードごとに一意である必要があります")

    nearest_pairs = _nearest_card_pairs(embeddings, min(neighbors, len(cards) - 1))
    groups = [Group(index, (index,), card.text) for index, card in enumerate(cards)]
    owner = list(range(len(cards)))
    roots = set(owner)
    decisions = []
    evaluated = set()
    tokens = 0
    reflections = 0
    reflection_tokens = 0
    stop_reason = "no_eligible_candidates"

    with ThreadPoolExecutor(max_workers=workers) as executor:
        while True:
            candidates = {}
            for left_card, right_card, similarity in nearest_pairs:
                left, right = sorted((owner[left_card], owner[right_card]))
                pair = (left, right)
                if left == right or pair in evaluated:
                    continue
                if len(groups[left].members) + len(groups[right].members) <= max_group_size:
                    candidates[pair] = max(candidates.get(pair, -np.inf), similarity)

            if not candidates:
                break
            remaining = max_evaluations - len(decisions)
            if remaining == 0:
                stop_reason = "evaluation_limit"
                break

            # 近さは評価順にだけ使う。複数の統合が競合した場合も、残った束を次の周回で判定する。
            pairs = sorted(candidates, key=lambda pair: (-candidates[pair], pair))[:remaining]
            # 接続エラーの際に、残りの候補をすべて課金対象のリクエストとして送らない。
            batches = (
                executor.map(judge, (groups[left] for left, _ in batch), (groups[right] for _, right in batch))
                for batch in batched(pairs, workers)
            )
            replies = chain.from_iterable(batches)
            for (left, right), (decision, used_tokens) in zip(pairs, replies, strict=True):
                tokens += used_tokens
                evaluated.add((left, right))
                entry = {"children": [left, right], **decision.model_dump()}
                decisions.append(entry)
                if decision.decision != "merge":
                    entry["status"] = decision.decision
                    continue

                members = tuple(sorted(groups[left].members + groups[right].members))
                why_rejected = _rejected_merge(decision, [cards[index] for index in members])
                if why_rejected:
                    entry["status"] = "invalid_evidence"
                    entry["validation_error"] = why_rejected
                    continue
                if left not in roots or right not in roots:
                    entry["status"] = "superseded_candidate"
                    continue

                if reflect is not None and len(members) >= reflect_from_size:
                    decision, used_tokens = reflect(groups[left], groups[right], decision.label)
                    tokens += used_tokens
                    reflections += 1
                    reflection_tokens += used_tokens
                    entry["reflection"] = decision.model_dump()
                    if decision.decision != "merge":
                        entry["status"] = "reflection_rejected"
                        continue
                    why_rejected = _rejected_merge(decision, [cards[index] for index in members])
                    if why_rejected:
                        entry["status"] = "reflection_invalid_evidence"
                        entry["validation_error"] = why_rejected
                        continue

                group = Group(len(groups), members, decision.label.strip(), (left, right))
                groups.append(group)
                roots.difference_update((left, right))
                roots.add(group.id)
                for index in members:
                    owner[index] = group.id
                entry["status"] = "accepted"
                entry["group"] = group.id

    return {
        "schema_version": 1,
        "cards": [{"id": card.id, "text": card.text} for card in cards],
        "roots": sorted(roots),
        "nodes": [
            {
                "id": group.id,
                "label": group.label,
                "card_ids": [cards[index].id for index in group.members],
                "children": list(group.children or ()),
            }
            for group in groups
        ],
        "decisions": decisions,
        "reflection_count": reflections,
        "reflection_token_usage": reflection_tokens,
        "stop_reason": stop_reason,
        "token_usage": tokens,
    }
