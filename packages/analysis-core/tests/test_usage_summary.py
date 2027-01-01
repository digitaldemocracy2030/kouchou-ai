"""実行記録の要約（kouchou-usage-summary）のテスト。貼って公開される文面なので、漏れないことを中心に見る。"""

import json
import os
import socket
import subprocess
import sys

import pytest

from analysis_core.usage_summary import HIDDEN, main

SECRET = "HIMITSU"


def job(step, model=None, duration=95.4, tokens=(312_345, 42_111), completed="2026-12-29T01:02:03", **params):
    if model:
        params["model"] = model
    return {
        "step": step,
        "completed": completed,
        "duration": duration,
        "params": params,
        "token_usage": sum(tokens),
        "token_input": tokens[0],
        "token_output": tokens[1],
    }


def make_status(**overrides):
    return {
        "status": "completed",
        "end_time": "2026-12-29T01:02:03",
        "provider": "openai",
        "model": "gpt-5.6-luna",
        "is_embedded_at_local": False,
        "completed_jobs": [
            job("extraction", "gpt-5.6-luna", workers=30, limit=100_000),
            job("hierarchical_aggregation", duration=0.02, tokens=(0, 0)),
        ],
        **overrides,
    }


def make_result(**overrides):
    return {
        "comment_num": 12_422,
        "arguments": [{}] * 618,
        "generator": {"name": "kouchou-ai-analysis-core", "version": "0.4.0"},
        **overrides,
    }


@pytest.fixture
def summarize(tmp_path, capsys):
    """status と結果 JSON を置いて CLI を動かし、(終了コード, 標準出力, 標準エラー) を返す。"""

    def run(status, result=None):
        (tmp_path / "hierarchical_status.json").write_text(json.dumps(status), encoding="utf-8")
        if result is not None:
            (tmp_path / "hierarchical_result.json").write_text(json.dumps(result), encoding="utf-8")
        code = main([str(tmp_path)])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def rows(out):
    """表の行を、セルのリストで返す（見出しを除く）。"""
    table = [line for line in out.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in table[2:]]


def test_summary_of_completed_report(summarize):
    code, out, _ = summarize(make_status(), make_result())

    assert code == 0
    assert out.startswith("kouchou-usage/1\n")
    assert "- analysis-core: 0.4.0\n" in out
    assert "- 実行した年月: 2026-12\n" in out
    assert "- 回答: 約 12000 件" in out
    assert "- 意見: 約 620 件" in out
    assert rows(out) == [
        ["extraction", "gpt-5.6-luna", "95", "310000", "42000", "30", "今回"],
        ["hierarchical_aggregation", "-", "1 未満", "-", "-", "-", "今回"],
        ["合計（今回）", "", "95", "310000", "42000", "", ""],
    ]


def test_no_private_value_appears(summarize):
    """利用者が自由に書ける値と環境の値は、どこにあっても出ない。"""
    private_job = {**job("extraction", SECRET, prompt=SECRET, workers=SECRET, properties=[SECRET]), "error": SECRET}
    status = make_status(
        name=SECRET,
        input=SECRET,
        output_dir=SECRET,
        question=SECRET,
        intro=SECRET,
        model=SECRET,
        local_llm_address=SECRET,
        error=SECRET,
        purpose=SECRET,
        analysis_mode=SECRET,
        end_time=SECRET,
        _output_base_dir=f"/home/{SECRET}",
        unknown_future_key=SECRET,
        completed_jobs=[private_job, job(SECRET, SECRET, duration=SECRET)],
        previously_completed_jobs=[job("embedding", SECRET), job(SECRET)],
    )
    result = make_result(
        overview=SECRET,
        arguments=[{"argument": SECRET}],
        generator={"version": f"0.4.0+{SECRET}"},
        config={"question": SECRET},
    )

    for provider in ("openai", "azure", "gemini", "openrouter", "local", SECRET):
        code, out, err = summarize({**status, "provider": provider}, result)
        assert code == 0
        assert SECRET not in out + err


@pytest.mark.parametrize(
    ("provider", "model", "shown"),
    [
        ("openai", "gpt-5.6-luna", True),
        ("openai", "gpt-9-mini-2028-01-31", True),  # カタログに無い新しいモデル
        ("openai", "gpt-4o-2024-08-06", True),
        ("openai", "o3-mini", True),
        ("openai", "gpt-4o-example-city", False),
        ("openai", "ft:gpt-4o-mini:example-city::abc123", False),
        ("openai", "gpt-5.6-luna\n| x", False),
        ("gemini", "gemini-3.5-flash-lite", True),
        ("gemini", "gemini-example-city", False),
        ("openrouter", "openai/gpt-4o-2024-08-06", True),
        ("openrouter", "meta-llama/llama-4-scout:free", True),
        ("openrouter", "@preset/example-city", False),
        ("azure", "gpt-5.6-luna", False),  # 実際に使ったデプロイは記録に無い
        ("local", "gpt-5.6-luna", False),
    ],
)
def test_model_name_is_shown_only_when_it_looks_official(summarize, provider, model, shown):
    _, out, err = summarize(make_status(provider=provider, completed_jobs=[job("extraction", model)]), make_result())

    assert rows(out)[0][1] == (model if shown else HIDDEN)
    assert ("自分で書き足してください" in err) is not shown


def test_each_step_shows_its_own_model(summarize):
    jobs = [job("extraction", "gpt-5.6-luna"), job("hierarchical_overview", "gpt-5.6-terra")]
    _, out, _ = summarize(make_status(completed_jobs=jobs), make_result())

    assert [row[1] for row in rows(out)[:2]] == ["gpt-5.6-luna", "gpt-5.6-terra"]


@pytest.mark.parametrize(
    ("provider", "local", "expected"),
    [("openai", False, "text-embedding-3-small"), ("openai", True, "ローカル埋め込み"), ("gemini", False, HIDDEN)],
)
def test_embedding_model(summarize, provider, local, expected):
    """設定の名前と実際のモデルが違う時（ローカル、Gemini の置き換え）は、設定の名前を出さない。"""
    jobs = [job("embedding", "text-embedding-3-small", tokens=(0, 0))]
    _, out, _ = summarize(
        make_status(provider=provider, is_embedded_at_local=local, completed_jobs=jobs), make_result()
    )

    assert rows(out)[0][1] == expected


def test_steps_from_earlier_runs_are_marked_and_not_totaled(summarize):
    status = make_status(
        completed_jobs=[job("hierarchical_overview", "gpt-5.6-luna", duration=12, tokens=(1000, 200))],
        previously_completed_jobs=[job("extraction", "gpt-5.6-luna", duration=500)],
    )
    _, out, _ = summarize(status, make_result())

    _, earlier, total = rows(out)
    assert earlier[0] == "extraction"
    assert earlier[1] == HIDDEN  # 前回の provider は記録に無い
    assert earlier[-1] == "以前"
    assert total[2:5] == ["12", "1000", "200"]


def test_small_counts_are_not_exact(summarize):
    _, out, _ = summarize(make_status(), make_result(comment_num=9, arguments=[{}] * 3))

    assert "- 回答: 10 件未満" in out
    assert "- 意見: 10 件未満" in out


def test_answers_are_capped_by_limit(summarize):
    """後から設定の上限だけを変えて別の工程を実行しても、抽出した時の上限を使う。"""
    status = make_status(
        extraction={"limit": 500},
        completed_jobs=[job("hierarchical_aggregation")],
        previously_completed_jobs=[job("extraction", limit=100)],
    )
    _, out, _ = summarize(status, make_result())

    assert "- 回答: 約 100 件" in out


@pytest.mark.parametrize("later_step", [None, "embedding"])
def test_stale_result_is_not_used_until_aggregation_catches_up(summarize, later_step):
    """抽出だけをやり直した後に、別の工程だけを実行しても、古い結果 JSON の件数は出さない。"""
    extraction = job("extraction", limit=1000, completed="2026-12-29T02:00:00")
    aggregation = job("hierarchical_aggregation", completed="2026-12-28T00:00:00")
    if later_step is None:
        current, previous = [extraction], [aggregation]
    else:
        current = [job(later_step, completed="2026-12-29T03:00:00")]
        previous = [extraction, aggregation]
    _, out, _ = summarize(make_status(completed_jobs=current, previously_completed_jobs=previous), make_result())

    assert "- 回答: 不明" in out
    assert "- 意見: 不明" in out
    assert "- analysis-core: 不明" in out


def test_old_status_without_durations_is_not_reported_as_zero_seconds(summarize):
    """analysis-core 0.4.0 より前は、全工程の duration が 0.0 と記録されていた。"""
    _, out, err = summarize(make_status(completed_jobs=[job("extraction", "gpt-5.6-luna", duration=0.0)]))

    assert [row[2] for row in rows(out)] == ["-", "-"]
    assert "0.4.0 以降" in err


@pytest.mark.parametrize("state", ["running", "error", None])
def test_unfinished_report_is_rejected(summarize, state):
    code, out, err = summarize(make_status(status=state, error=SECRET), make_result())

    assert (code, out) == (1, "")
    assert "完了していない" in err
    assert SECRET not in err


@pytest.mark.parametrize("content", [None, "{broken", "[]"])
def test_unreadable_status_is_rejected(tmp_path, capsys, content):
    if content is not None:
        (tmp_path / "hierarchical_status.json").write_text(content, encoding="utf-8")

    assert main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "hierarchical_status.json" in captured.err


def test_no_network_and_no_file_changes(summarize, tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("network access")

    monkeypatch.setattr(socket, "socket", no_network)
    status, result = make_status(), make_result()
    code, _, _ = summarize(status, result)

    assert code == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["hierarchical_result.json", "hierarchical_status.json"]
    assert json.loads((tmp_path / "hierarchical_status.json").read_text(encoding="utf-8")) == status
    assert json.loads((tmp_path / "hierarchical_result.json").read_text(encoding="utf-8")) == result


def test_runs_as_module_and_keeps_advice_out_of_stdout(tmp_path):
    (tmp_path / "hierarchical_status.json").write_text(json.dumps(make_status()), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-m", "analysis_core.usage_summary", str(tmp_path)],
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        check=True,
    )

    assert done.stdout.startswith("kouchou-usage/1")
    assert "貼る前に" not in done.stdout
    assert "貼る前に" in done.stderr
