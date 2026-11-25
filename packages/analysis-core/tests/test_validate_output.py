import copy
import json
from pathlib import Path

import pytest

from analysis_core.validate_output import main, validate_output

REPORT = {
    "clusters": [
        {"id": "0", "parent": "", "label": "all", "takeaway": "", "value": 1},
        {"id": "1", "parent": "0", "label": "one", "takeaway": "", "value": 1},
    ],
    "arguments": [{"arg_id": "a", "argument": "opinion", "x": 0, "y": 1, "cluster_ids": ["0", "1"]}],
}
TREES = json.loads((Path(__file__).parents[3] / "test/fixtures/report-count-trees.json").read_text(encoding="utf-8"))


def test_valid_report_is_not_mutated():
    data = copy.deepcopy(REPORT)
    assert validate_output(data) == []
    assert data == REPORT


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r["clusters"][1].update(parent="missing"),
        lambda r: r["clusters"][1].update(parent="1"),
        lambda r: r["clusters"][1].update(value=-1),
        lambda r: r["arguments"][0].update(cluster_ids=["0", "missing"]),
        lambda r: r["arguments"][0].update(cluster_ids=["1"]),
        lambda r: r["arguments"][0].update(arg_id="0"),
        lambda r: r["arguments"][0].update(x=float("nan")),
        lambda r: r["clusters"].append(r["clusters"][1]),
        lambda r: r["clusters"][1].update(parent=[]),
        lambda r: r["arguments"][0].update(x=10**1000),
    ],
)
def test_invalid_references_and_values(mutate):
    data = copy.deepcopy(REPORT)
    mutate(data)
    assert validate_output(data)


@pytest.mark.parametrize("tree", TREES)
def test_stored_counts_against_every_opinion_subset(tree):
    parents = tree["parents"]
    placements = tree["placements"]

    def path_for(node):
        path = []
        while node >= 0:
            path.append(f"cluster-{node}")
            node = parents[node]
        return path[::-1]

    for mask in range(1 << len(placements)):
        counts = [0] * len(parents)
        opinions = []
        for index, node in enumerate(placements):
            if mask & (1 << index):
                counts[node] += 1
                opinions.append(
                    {"arg_id": f"arg-{index}", "argument": "opinion", "x": 0, "y": 1, "cluster_ids": path_for(node)}
                )
        for node in range(len(parents) - 1, 0, -1):
            counts[parents[node]] += counts[node]
        clusters = [
            {
                "id": f"cluster-{node}",
                "parent": f"cluster-{parent}" if parent >= 0 else "",
                "label": "cluster",
                "takeaway": "",
                "value": counts[node],
            }
            for node, parent in enumerate(parents)
        ]
        report = {"clusters": clusters, "arguments": opinions}
        assert validate_output(report) == []

        for node, cluster in enumerate(clusters):
            cluster["value"] += 1
            assert validate_output(report) == [
                f"clusters[{node}]: value does not match the number of assigned opinions"
            ]
            cluster["value"] -= 1


def test_saved_zero_with_one_assigned_opinion_is_invalid():
    data = copy.deepcopy(REPORT)
    data["clusters"][1]["value"] = 0
    assert validate_output(data) == ["clusters[1]: value does not match the number of assigned opinions"]


def test_root_cannot_repeat_in_an_opinion_path():
    data = copy.deepcopy(REPORT)
    data["clusters"][0]["parent"] = "0"
    data["arguments"][0]["cluster_ids"] = ["0", "0", "1"]
    assert validate_output(data) == ["arguments[0]: repeated cluster in path"]


def test_cli_exit_codes_and_no_original_text_in_errors(tmp_path, capsys):
    path = tmp_path / "report.json"
    assert main([str(path)]) == 2
    path.write_text(json.dumps(REPORT))
    assert main([str(path)]) == 0
    path.write_text('{"clusters": [], "arguments": [], "private": "private original"}')
    assert main([str(path)]) == 1
    assert "private original" not in capsys.readouterr().out
