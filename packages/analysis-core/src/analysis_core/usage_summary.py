"""分析の実行記録（モデルごとの処理時間と token 数）を、共有できる形に要約する CLI。

    kouchou-usage-summary outputs/<name>

標準出力に出すだけで、ファイルへの書き込みも通信もしない（#1308）。
貼る前提の文面なので、status から危ない項目を消すのではなく、載せてよい項目だけを写す。
知らない項目・知らないモデル名の形は出さない。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from analysis_core.purpose import GENERAL, PURPOSES

SUMMARY_FORMAT = "kouchou-usage/1"
NO_RECORD = "-"
HIDDEN = "非表示"

PROVIDERS = ("openai", "azure", "gemini", "openrouter", "local")
ANALYSIS_MODES = ("hierarchical", "llm_grouping")

# OpenAI と Gemini のモデル名は、公式の名前に使われる語と数字だけでできている時に出す。
# 接続先を差し替えると自由な名前を付けられ、組織名が入りうる（gpt-4o-<組織名>、ft:...:<組織名>:... など）。
_MODEL_WORDS = (
    r"(?:\d+(?:\.\d+)?o?"
    r"|mini|nano|micro|pro|turbo|luna|terra|sol|flash|lite|chat|codex|preview|exp|latest|embedding|small|large)"
)
_MODEL_NAME_PATTERNS = {
    "openai": re.compile(rf"(?:(?:chat)?gpt|o\d|text-embedding)(?:-{_MODEL_WORDS})*"),
    "gemini": re.compile(rf"gemini(?:-{_MODEL_WORDS})+"),
    # OpenRouter は公開の一覧にある「提供元/モデル」。利用者が名付ける @preset/... は合わない
    "openrouter": re.compile(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9.-]*(?::[a-z]+)?"),
}


class SummaryError(Exception):
    """要約を出せない理由。メッセージはそのまま利用者に見せるので、status の値を入れない。"""


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _jobs(value: Any) -> list[dict[str, Any]]:
    return [job for job in value if isinstance(job, dict)] if isinstance(value, list) else []


def _latest_job(jobs: list[dict[str, Any]], step: str) -> dict[str, Any]:
    """工程の最新の記録を返す。jobs は、今回の実行、以前の実行の順に並んでいること。"""
    return next((job for job in jobs if job.get("step") == step), {})


def _completed_at(job: dict[str, Any]) -> str:
    """完了時刻（ISO 形式なので文字列のまま比べられる）。記録が無ければ空文字列。"""
    completed = job.get("completed")
    return completed if isinstance(completed, str) else ""


def _positive(value: Any) -> float | None:
    """正の有限の数だけを返す。0 は「記録していない」工程や版と区別できないので、記録なしとして扱う。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return value


def _round(value: float | None) -> str:
    """有効数字 2 桁に丸める。正確な値だと、公開レポートの件数などと突き合わせて組織を特定できる。"""
    if value is None:
        return NO_RECORD
    rounded = float(f"{value:.1e}")
    return str(int(rounded)) if rounded >= 10 else f"{rounded:.1f}"


def _seconds(value: float | None) -> str:
    return "1 未満" if value is not None and value < 1 else _round(value)


def _count(value: float | None) -> str:
    if value is None:
        return "不明"
    return "10 件未満" if value < 10 else f"約 {_round(value)} 件"


def _known(value: Any, choices: tuple[str, ...]) -> str:
    return value if isinstance(value, str) and value in choices else "その他"


def _model(provider: Any, model: Any) -> str:
    """公開されているモデル名の形に合う時だけ返す。azure（実際のモデルが記録に無い）と local は常に伏せる。"""
    if not model:
        return NO_RECORD
    pattern = _MODEL_NAME_PATTERNS.get(provider) if isinstance(provider, str) else None
    return model if pattern and isinstance(model, str) and pattern.fullmatch(model) else HIDDEN


def _known_steps() -> set[str]:
    from analysis_core.core.orchestration import get_specs_path_for_mode, load_specs

    return {spec["step"] for mode in ANALYSIS_MODES for spec in load_specs(get_specs_path_for_mode(mode))}


def _row(job: dict[str, Any], status: dict[str, Any], steps: set[str], current: bool) -> list[str]:
    step = job.get("step")
    params = _dict(job.get("params"))
    if step == "embedding" and current and status.get("is_embedded_at_local") is True:
        model = "ローカル埋め込み"
    elif current:
        model = _model(status.get("provider"), params.get("model"))
    else:
        # 工程の記録に provider は無い。今回と違う provider だったかもしれないので、名前を判定できない
        model = HIDDEN if params.get("model") else NO_RECORD
    workers = _positive(params.get("workers"))
    return [
        step if isinstance(step, str) and step in steps else "その他",
        model,
        _seconds(_positive(job.get("duration"))),
        _round(_positive(job.get("token_input"))),
        _round(_positive(job.get("token_output"))),
        str(int(workers)) if workers else NO_RECORD,
        "今回" if current else "以前",
    ]


def _total_row(jobs: list[dict[str, Any]]) -> list[str]:
    def total(key: str) -> float | None:
        return _positive(sum(_positive(job.get(key)) or 0 for job in jobs))

    return [
        "合計（今回）",
        "",
        _seconds(total("duration")),
        _round(total("token_input")),
        _round(total("token_output")),
        "",
        "",
    ]


def build_summary(status: dict[str, Any], result: dict[str, Any]) -> str:
    """完了したレポートの status と結果 JSON から、貼り付け用の Markdown を作る。"""
    steps = _known_steps()
    current = _jobs(status.get("completed_jobs"))
    previous = _jobs(status.get("previously_completed_jobs"))
    extraction = _latest_job(current + previous, "extraction")
    aggregation = _latest_job(current + previous, "hierarchical_aggregation")

    # 抽出の後に集計していなければ（--only extraction など）、結果 JSON は古い抽出のまま
    if _completed_at(extraction) > _completed_at(aggregation):
        result = {}
    comments = _positive(result.get("comment_num"))
    # status の extraction.limit は最後の実行の設定なので、抽出した時の記録から取る
    limit = _positive(_dict(extraction.get("params")).get("limit"))
    comments = min(comments, limit) if comments is not None and limit is not None else None
    arguments = result.get("arguments")
    version = _dict(result.get("generator")).get("version")
    if not (isinstance(version, str) and re.fullmatch(r"\d+(?:\.\d+){1,3}(?:(?:a|b|rc|\.dev|\.post)\d+)?", version)):
        version = "不明"
    end_time = status.get("end_time")
    month = re.match(r"\d{4}-\d{2}(?=-)", end_time) if isinstance(end_time, str) else None

    lines = [
        SUMMARY_FORMAT,
        "",
        f"- analysis-core: {version}",
        f"- 実行した年月: {month.group() if month else '不明'}",
        f"- AI の提供元: {_known(status.get('provider'), PROVIDERS)}",
        f"- 分析方式: {_known(status.get('analysis_mode') or ANALYSIS_MODES[0], ANALYSIS_MODES)}",
        f"- 用途（purpose）: {_known(status.get('purpose') or GENERAL, PURPOSES)}",
        f"- 回答: {_count(comments)}（入力の行数。上限で絞った時は上限の件数。空の回答も数える）",
        f"- 意見: {_count(_positive(len(arguments)) if isinstance(arguments, list) else None)}",
        "",
        "| 工程 | モデル | 時間（秒） | 入力 token | 出力 token | workers | 実行 |",
        "|---|---|---|---|---|---|---|",
    ]
    rows = [_row(job, status, steps, current=True) for job in current]
    rows += [_row(job, status, steps, current=False) for job in previous]
    rows.append(_total_row(current))
    lines += [f"| {' | '.join(row)} |" for row in rows]
    lines += [
        "",
        f"件数・時間・token は有効数字 2 桁に丸めています。「{NO_RECORD}」は記録がないか、使っていない項目です。",
        "埋め込みの token、再試行の回数、Flex で処理されたかは、記録がありません。",
    ]
    return "\n".join(lines)


def _advice(summary: str, status: dict[str, Any]) -> list[str]:
    """貼り付ける文面には含めない、利用者への案内。"""
    advice = []
    if not any(_positive(job.get("duration")) for job in _jobs(status.get("completed_jobs"))):
        advice.append("今回の実行の処理時間がありません。analysis-core 0.4.0 以降で、新しく分析し直すと記録されます。")
    if HIDDEN in summary:
        advice.append("「非表示」のモデル名は、公開してよければ自分で書き足してください。")
    advice.append("貼る前に、組織名や接続先が入っていないか確かめてください。")
    return advice


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SummaryError(f"{path.name} がありません。分析の出力ディレクトリを指定してください。") from None
    except (OSError, ValueError):
        raise SummaryError(f"{path.name} を読めません。") from None
    if not isinstance(data, dict):
        raise SummaryError(f"{path.name} の形式が違います。")
    return data


def load_report(output_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    status = _read_json(output_dir / "hierarchical_status.json")
    if status.get("status") != "completed":
        # 失敗した工程の時間と token は記録に無く、結果 JSON は前回のものが残っていることがある
        raise SummaryError("分析が完了していないので、要約を出せません（実行中か、失敗しています）。")
    result_path = output_dir / "hierarchical_result.json"
    return status, _read_json(result_path) if result_path.exists() else {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kouchou-usage-summary",
        description="分析の処理時間と token 数を、共有できる形に要約して表示する（送信も保存もしない）",
    )
    parser.add_argument("output_dir", type=Path, help="分析の出力ディレクトリ（例: outputs/config）")
    args = parser.parse_args(argv)
    try:
        status, result = load_report(args.output_dir)
    except SummaryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    summary = build_summary(status, result)
    print(summary, flush=True)
    # 案内は標準エラーに出し、ファイルやクリップボードへ渡した時に混ざらないようにする
    print("\n" + "\n".join(_advice(summary, status)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
