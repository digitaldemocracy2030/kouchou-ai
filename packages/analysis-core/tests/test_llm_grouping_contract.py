"""LLM 直接グルーピングの、LLM への要求・グループ数・割当の扱い・クラスタ表を固定するテスト。

ミューテーションテストで、壊しても既存テストが気づかなかった振る舞いを集めている。
"""

import importlib
import json
import pickle

import numpy as np
import polars as pl
import pytest

grouping = importlib.import_module("analysis_core.steps.llm_grouping")

TRANSPORT = {"label": "交通", "description": "公共交通に関する意見"}
PARK = {"label": "公園", "description": "公園整備に関する意見"}


class FakeUMAP:
    """fit を省き、n_neighbors だけを記録する。"""

    seen_n_neighbors: list[int] = []

    def __init__(self, n_components, n_neighbors, **kwargs):
        self.n_components = n_components
        FakeUMAP.seen_n_neighbors.append(n_neighbors)

    def fit_transform(self, embeddings):
        return np.asarray(embeddings)[:, : self.n_components]


@pytest.fixture(autouse=True)
def fake_umap(monkeypatch):
    FakeUMAP.seen_n_neighbors = []
    monkeypatch.setattr(grouping, "_load_clustering_dependencies", lambda: (FakeUMAP, None, None))


def _write_inputs(tmp_path, count):
    out = tmp_path / "demo"
    out.mkdir()
    arg_ids = [f"A{i}_0" for i in range(count)]
    pl.DataFrame({"arg-id": arg_ids, "argument": [f"意見{i}番" for i in range(count)]}).write_csv(out / "args.csv")
    with open(out / "embeddings.pkl", "wb") as f:
        pickle.dump([{"arg-id": a, "embedding": [float(i), 0.5, 1.0]} for i, a in enumerate(arg_ids)], f)
    return out


def _config(tmp_path, **llm_grouping):
    return {
        "output_dir": "demo",
        "_output_base_dir": str(tmp_path),
        "question": "住みやすい街にするには？",
        "provider": "local",
        "local_llm_address": "llm.example:1234",
        "llm_grouping": {
            "discovery_prompt": "discover",
            "assignment_prompt": "assign",
            "model": "dummy-model",
            **llm_grouping,
        },
    }


def _fake_llm(monkeypatch, *, groups=(TRANSPORT, PARK), assign_to="g1"):
    """発見・割当の要求を記録し、応答スキーマに応じて答える。"""
    calls = []

    def fake_request(**kwargs):
        calls.append(kwargs)
        if kwargs["json_schema"] is grouping.GroupDiscoveryResponse:
            return json.dumps({"groups": list(groups)}), 1, 1, 2
        lines = kwargs["messages"][1]["content"].split("意見一覧:\n")[1].splitlines()
        ids = [line.removeprefix("- ").split(":")[0] for line in lines]
        return {"assignments": [{"arg_id": i, "group_id": assign_to} for i in ids]}, 1, 1, 2

    monkeypatch.setattr(grouping, "request_to_chat_ai", fake_request)
    return calls


def test_step_sends_configured_model_prompt_and_connection_to_both_requests(tmp_path, monkeypatch):
    _write_inputs(tmp_path, 5)
    calls = _fake_llm(monkeypatch)

    grouping.llm_grouping(_config(tmp_path, group_count=3))

    discovery, assignment = calls
    assert discovery["json_schema"] is grouping.GroupDiscoveryResponse
    assert assignment["json_schema"] is grouping.GroupAssignmentResponse
    for call, prompt in ((discovery, "discover"), (assignment, "assign")):
        assert call["model"] == "dummy-model"
        assert call["provider"] == "local"
        assert call["local_llm_address"] == "llm.example:1234"
        assert call["timeout_seconds"] == grouping.LLM_GROUPING_TIMEOUT_SECONDS
        assert [m["role"] for m in call["messages"]] == ["system", "user"]
        assert call["messages"][0]["content"] == prompt

    discovery_text = discovery["messages"][1]["content"]
    assert "住みやすい街にするには？" in discovery_text
    assert "3 個前後" in discovery_text
    assert {f"- 意見{i}番" for i in range(5)} <= set(discovery_text.splitlines())

    # 割当は、発見したグループの名前と説明を読んで行う。指定カテゴリ用の「その他」への誘導は入らない
    assignment_text = assignment["messages"][1]["content"]
    assert "- g1: 交通\n  公共交通に関する意見\n- g2: 公園\n  公園整備に関する意見\n" in assignment_text
    assert "無理に分類せず" not in assignment_text


def test_sizes_missing_in_old_configs_use_the_defaults(tmp_path, monkeypatch):
    """旧レポートの設定では件数が null になる。発見は 200 件の抽出、割当は 25 件ずつになる。"""
    _write_inputs(tmp_path, 201)
    calls = _fake_llm(monkeypatch)

    grouping.llm_grouping(_config(tmp_path, discovery_sample_size=None, assignment_batch_size=None))

    assert calls[0]["messages"][1]["content"].count("- 意見") == 200
    assert [c["messages"][1]["content"].count("- A") for c in calls[1:]] == [25] * 8 + [1]


def test_discovery_sample_is_the_same_on_every_run(monkeypatch):
    calls = _fake_llm(monkeypatch)
    for _ in range(2):
        grouping._discover_groups(
            arguments=[f"意見{i}番" for i in range(100)],
            question="q",
            group_count=2,
            sample_size=10,
            prompt="p",
            model="m",
            provider="local",
            local_llm_address=None,
            config={},
        )
    assert calls[0]["messages"] == calls[1]["messages"]


def test_discovery_fills_missing_label_and_description(monkeypatch):
    _fake_llm(monkeypatch, groups=[TRANSPORT, {}])
    groups = grouping._discover_groups(
        arguments=["a"],
        question="q",
        group_count=2,
        sample_size=1,
        prompt="p",
        model="m",
        provider="local",
        local_llm_address=None,
        config={},
    )
    assert groups == [
        grouping.GroupDefinition("g1", "交通", "公共交通に関する意見"),
        grouping.GroupDefinition("g2", "グループ 2", ""),
    ]


@pytest.mark.parametrize(
    ("config", "argument_count", "expected"),
    [
        ({"llm_grouping": {"group_count": 1}}, 10, 1),
        ({"llm_grouping": {"group_count": 5}}, 3, 3),
        ({"llm_grouping": {"group_count": 5}}, 1, 1),
        # group_count が無ければ、管理画面で指定したクラスタ数の 1 階層目を使う
        ({"llm_grouping": {"group_count": None}, "hierarchical_clustering": {"cluster_nums": [7, 49]}}, 100, 7),
        ({"hierarchical_clustering": {"cluster_nums": [1, 3]}}, 10, 1),
        ({"hierarchical_clustering": {"cluster_nums": [7, 49]}}, 3, 3),
        ({"hierarchical_clustering": {"cluster_nums": [7, 49]}}, 1, 1),
        # どちらも無ければ意見数から決める
        ({"llm_grouping": {"group_count": None}, "hierarchical_clustering": {}}, 125, 5),
        ({}, 1, 2),
    ],
)
def test_group_count_comes_from_step_then_cluster_nums_then_argument_count(config, argument_count, expected):
    assert grouping._resolve_group_count(config, argument_count) == expected


def _scripted_llm(monkeypatch, answers):
    """呼び出しごとに answers の割当を順に返し（例外ならそれを投げ）、聞かれた意見の id を記録する。"""
    asked = []

    def fake_request(**kwargs):
        lines = kwargs["messages"][1]["content"].split("意見一覧:\n")[1].splitlines()
        asked.append([line.removeprefix("- ").split(":")[0] for line in lines])
        answer = answers[len(asked) - 1]
        if isinstance(answer, Exception):
            raise answer
        return {"assignments": [{"arg_id": a, "group_id": g} for a, g in answer.items()]}, 1, 1, 2

    monkeypatch.setattr(grouping, "request_to_chat_ai", fake_request)
    return asked


def test_only_missing_or_invalid_assignments_are_asked_again(monkeypatch):
    asked = _scripted_llm(monkeypatch, [{"a1": "g2", "a3": "g99"}, {"a2": "g2", "a3": "g1"}])
    summary = {}

    assert _assign(["a1", "a2", "a3"], summary=summary) == {"a1": "g2", "a2": "g2", "a3": "g1"}
    assert asked == [["a1", "a2", "a3"], ["a2", "a3"]]
    assert summary == {
        "total": 3,
        "retried": 2,
        "unresolved": {"missing": 0, "invalid_group_id": 0},
        "unresolved_group_id": None,
    }


def test_complete_assignment_is_asked_once(monkeypatch, caplog):
    asked = _scripted_llm(monkeypatch, [{"a1": "g2", "a2": "g1"}])
    assert _assign(["a1", "a2"]) == {"a1": "g2", "a2": "g1"}
    assert len(asked) == 1
    assert not caplog.records


@pytest.mark.parametrize(("other_group_id", "expected"), [(None, "unassigned"), ("g2", "g2")])
def test_assignments_still_broken_after_retries_never_go_to_the_first_group(
    monkeypatch, caplog, other_group_id, expected
):
    # LLM が arg_id の欄に group_id を書いた、実際に起きた壊れ方（a2 は応答に無い扱いになる）
    broken = {"g1": "g1", "a3": "g99"}
    _scripted_llm(monkeypatch, [{"a1": "g1", **broken}, broken, broken])
    summary, config = {}, {}

    result = _assign(["a1", "a2", "a3"], other_group_id=other_group_id, summary=summary, config=config)

    assert result == {"a1": "g1", "a2": expected, "a3": expected}
    assert summary["retried"] == 2
    assert summary["unresolved"] == {"missing": 1, "invalid_group_id": 1}
    assert summary["unresolved_group_id"] == expected
    assert "2件" in caplog.text
    assert config["total_token_usage"] == 6


def test_failed_retry_keeps_the_assignments_already_made(monkeypatch, caplog):
    _scripted_llm(monkeypatch, [{"a1": "g2"}, TimeoutError("slow")])
    assert _assign(["a1", "a2"]) == {"a1": "g2", "a2": "unassigned"}
    assert "聞き直しに失敗" in caplog.text


@pytest.mark.parametrize(("assign_to", "has_unassigned"), [("g99", True), ("g1", False)])
def test_unassigned_group_appears_in_outputs_only_when_needed(tmp_path, monkeypatch, assign_to, has_unassigned):
    out = _write_inputs(tmp_path, 4)
    _fake_llm(monkeypatch, assign_to=assign_to)

    grouping.llm_grouping(_config(tmp_path, group_count=2))

    labels = {row["id"]: row for row in pl.read_csv(out / "hierarchical_merge_labels.csv").iter_rows(named=True)}
    assert ("unassigned" in labels) is has_unassigned
    if has_unassigned:
        assert (labels["unassigned"]["label"], labels["unassigned"]["value"]) == ("未分類", 4)
        assert labels["g1"]["value"] == 0
    summary = json.loads((out / grouping.ASSIGNMENT_SUMMARY_FILENAME).read_text(encoding="utf-8"))
    assert summary["unresolved"] == {"missing": 0, "invalid_group_id": 4 if has_unassigned else 0}


def test_predefined_category_may_use_the_unassigned_id(tmp_path, monkeypatch):
    out = _write_inputs(tmp_path, 4)
    _fake_llm(monkeypatch, assign_to="unassigned")

    grouping.llm_grouping(_config(tmp_path, predefined_groups=[{"id": "unassigned", "label": "交通"}]))

    labels = pl.read_csv(out / "hierarchical_merge_labels.csv")
    assert dict(labels.select("id", "label").rows()) == {"unassigned": "交通", "other": "その他"}
    assert len(labels) == 2


@pytest.mark.parametrize(
    "assignments",
    [
        [("a1", "g1"), ("a2", "g2"), ("a2", "g2")],
        [("a1", "g1"), ("a9", "g2")],
        [("a1", "g1"), ("a2", "g99")],
    ],
    ids=["duplicate", "wrong-arg-id", "unknown-group"],
)
def test_all_at_once_assignment_rejects_each_kind_of_broken_response(monkeypatch, assignments):
    response = {"assignments": [{"arg_id": a, "group_id": g} for a, g in assignments]}
    monkeypatch.setattr(grouping, "request_to_chat_ai", lambda **kwargs: (response, 1, 1, 2))
    with pytest.raises(ValueError, match="不完全"):
        _assign(["a1", "a2"], require_complete=True)


def _assign(arg_ids, **kwargs):
    kwargs.setdefault("config", {})
    return grouping._assign_groups(
        arg_ids=arg_ids,
        arguments=["x"] * len(arg_ids),
        groups=[grouping.GroupDefinition("g1", "交通", ""), grouping.GroupDefinition("g2", "公園", "")],
        batch_size=10,
        prompt="p",
        model="m",
        provider="local",
        local_llm_address=None,
        **kwargs,
    )


def test_predefined_categories_send_descriptions_and_the_other_group(tmp_path, monkeypatch):
    out = _write_inputs(tmp_path, 4)
    calls = _fake_llm(monkeypatch, assign_to="g99")

    grouping.llm_grouping(
        _config(tmp_path, predefined_groups=[TRANSPORT, "公園", {"label": "防災"}], other_group_label="どれでもない"),
    )

    # 発見の問い合わせは無い。2 回目以降は、存在しない group_id が返った意見の聞き直し
    assert all(call["json_schema"] is grouping.GroupAssignmentResponse for call in calls)
    assignment = calls[0]
    text = assignment["messages"][1]["content"]
    assert "- g1: 交通\n  公共交通に関する意見\n- g2: 公園\n  \n- g3: 防災\n  \n" in text
    assert f"- other: どれでもない\n  {grouping._DEFAULT_OTHER_DESCRIPTION}\n" in text
    assert "『どれでもない』(other) に割り当ててください" in text
    assert pl.read_csv(out / "hierarchical_clusters.csv")["cluster-level-1-id"].to_list() == ["other"] * 4


def test_merge_labels_table_has_counts_and_density_in_size_order(tmp_path):
    groups = [grouping.GroupDefinition(i, f"{i}の名前", f"{i}の説明") for i in ("empty", "one", "three")]
    path = tmp_path / "labels.csv"

    grouping._write_merge_labels(str(path), groups, {"a1": "three", "a2": "one", "a3": "three", "a4": "three"})

    # 割当の無いグループも 0 件として残す。密度の順位は大きい順に 1 → 0
    assert pl.read_csv(path, schema_overrides={"parent": pl.String}).rows(named=True) == [
        {
            "level": 1,
            "id": group_id,
            "label": f"{group_id}の名前",
            "description": f"{group_id}の説明",
            "value": value,
            "parent": "0",
            "density_rank_percentile": density,
        }
        for group_id, value, density in (("three", 3, 1.0), ("one", 1, 0.5), ("empty", 0, 0.0))
    ]


@pytest.mark.parametrize(("count", "expected"), [(1, [0.0]), (2, [1.0, 0.0])])
def test_merge_labels_density_with_one_or_two_groups(tmp_path, count, expected):
    groups = [grouping.GroupDefinition(f"g{i}", "x", "") for i in range(count)]
    path = tmp_path / "labels.csv"
    grouping._write_merge_labels(str(path), groups, {"a1": "g0"})
    assert pl.read_csv(path)["density_rank_percentile"].to_list() == expected


def test_coordinates_follow_arg_id_not_the_order_in_the_embeddings_file(tmp_path):
    out = _write_inputs(tmp_path, 5)
    with open(out / "embeddings.pkl", "rb") as f:
        rows = pickle.load(f)
    with open(out / "embeddings.pkl", "wb") as f:
        pickle.dump(rows[::-1], f)

    points = grouping._project_embeddings_to_xy(str(tmp_path), "demo", [f"A{i}_0" for i in range(5)])
    assert points[:, 0].tolist() == [0.0, 1.0, 2.0, 3.0, 4.0]


@pytest.mark.parametrize(("count", "n_neighbors"), [(4, [3]), (30, [15])])
def test_umap_neighbors_are_capped_by_the_number_of_arguments(tmp_path, count, n_neighbors):
    _write_inputs(tmp_path, count)
    grouping._project_embeddings_to_xy(str(tmp_path), "demo", [f"A{i}_0" for i in range(count)])
    assert FakeUMAP.seen_n_neighbors == n_neighbors


def test_single_argument_gets_a_coordinate(tmp_path):
    _write_inputs(tmp_path, 1)
    points = grouping._project_embeddings_to_xy(str(tmp_path), "demo", ["A0_0"])
    assert points.tolist() == [[0.0, 0.0]]
