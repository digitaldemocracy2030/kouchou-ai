"""Classify each extracted opinion with independent yes/no labels using an LLM.

The labels (by default ``hate_or_insult`` and ``policy_proposal``) are written to
``opinion_classifications.csv`` and merged into ``arguments[].attributes`` by the
aggregation step, so the public viewer's attribute filter can restrict a map to,
for example, policy proposals without any viewer change. Nothing is removed from
the analysis; the labels only add information.
"""

import json
import os
from collections.abc import Callable
from typing import Any

import polars as pl
from pydantic import BaseModel, create_model

from analysis_core.core import update_progress
from analysis_core.services.llm import raise_if_json_refusal, request_to_chat_ai
from analysis_core.services.timeouts import DEFAULT_REQUEST_TIMEOUT_SECONDS, resolve_timeout
from analysis_core.steps._per_opinion import PerOpinionBatchError, run_per_opinion
from analysis_core.steps.opinion_labels import (
    InvalidClassificationResponse,
    OpinionLabel,
    compute_label_ratios,
    format_label_value,
    label_definitions_for_summary,
    load_classification_response,
    parse_classification_response,
    resolve_classification_prompt,
    resolve_label_spec,
)

CLASSIFICATIONS_FILENAME = "opinion_classifications.csv"
SUMMARY_FILENAME = "opinion_classification_summary.json"
SUMMARY_NOTE = (
    "ラベルはLLMの判定で、人手による検証はしていません。比率は抽出された意見のうち各ラベルの定義に該当すると"
    "判定された件数の割合であり、投稿者や世論の代表値ではありません。定義はプロンプトを参照してください。"
)


class ClassificationBatchError(PerOpinionBatchError):
    """Some opinions could not be classified; partial results are not written."""

    task_name = "意見分類"


def build_response_model(label_ids: tuple[str, ...] | list[str]) -> type[BaseModel]:
    """Create a pydantic model with one required boolean field per label."""
    fields: dict[str, Any] = {label_id: (bool, ...) for label_id in label_ids}
    return create_model("OpinionClassificationResponse", **fields)


def classify_argument(
    text: str,
    prompt: str,
    label_ids: tuple[str, ...] | list[str],
    model: str,
    provider: str = "openai",
    local_llm_address: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    user_api_key: str | None = None,
) -> tuple[dict[str, bool], int, int, int]:
    """Send one opinion to the LLM and return its labels with token usage."""
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": text},
    ]
    response, token_input, token_output, token_total = request_to_chat_ai(
        messages=messages,
        model=model,
        is_json=False,
        json_schema=build_response_model(label_ids),
        provider=provider,
        local_llm_address=local_llm_address,
        user_api_key=user_api_key or os.getenv("USER_API_KEY"),
        timeout_seconds=timeout_seconds,
    )
    data = load_classification_response(response)
    # error / refusal という名前のラベルも定義できるので、ラベルが 1 つでもあれば拒否とみなさない
    if not any(label_id in data for label_id in label_ids):
        raise_if_json_refusal(data)
    labels = parse_classification_response(data, label_ids)
    return labels, token_input, token_output, token_total


def classify_batch(
    arg_ids: list[str],
    texts: list[str],
    prompt: str,
    label_ids: tuple[str, ...] | list[str],
    model: str,
    workers: int,
    provider: str = "openai",
    local_llm_address: str | None = None,
    config: dict | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    user_api_key: str | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> list[dict[str, bool]]:
    """Classify opinions with a pool of ``workers`` threads. Any failure aborts with the failed arg-ids.

    空いた worker にはすぐ次の意見を渡し、結果は入力順に返す。失敗を検知したら新しい要求は
    出さず、実行中の要求の完了を待ってから ClassificationBatchError を送出する。
    進捗（on_progress）は workers 件の完了ごとにまとめて呼ぶ。
    """

    def run(text: str):
        return classify_argument(
            text, prompt, label_ids, model, provider, local_llm_address, timeout_seconds, user_api_key
        )

    return run_per_opinion(
        arg_ids,
        texts,
        run,
        workers,
        config=config,
        user_api_key=user_api_key,
        invalid_response_type=InvalidClassificationResponse,
        error_type=ClassificationBatchError,
        task_name="意見分類",
        on_progress=on_progress,
    )


def write_classifications(path: str, arg_ids: list[str], rows: list[dict[str, bool]], label_ids) -> pl.DataFrame:
    """Write ``arg-id`` plus one ``yes``/``no`` column per label."""
    data: dict[str, list[str]] = {"arg-id": list(arg_ids)}
    for label_id in label_ids:
        data[label_id] = [format_label_value(row[label_id]) for row in rows]
    frame = pl.DataFrame(data)
    frame.write_csv(path)
    return frame


def build_summary(
    rows: list[dict[str, bool]],
    label_ids,
    *,
    provider: str,
    model: str,
    definitions: tuple[OpinionLabel | None, ...] = (),
) -> dict[str, Any]:
    summary = compute_label_ratios(rows, label_ids)
    summary.update({"provider": provider, "model": model, "label_ids": list(label_ids), "note": SUMMARY_NOTE})
    # 比率は定義に対してだけ意味を持つので、分かっている定義を並べて残す（利用者が書いたプロンプトの中の定義は除く）
    known = label_definitions_for_summary(definitions)
    if known:
        summary["label_definitions"] = known
    return summary


def opinion_classification(config: dict) -> None:
    """Classify every row of ``args.csv`` and write the CSV and summary files.

    Config should contain:
        - output_dir / _output_base_dir: where ``args.csv`` lives
        - provider, local_llm_address, user_api_key (optional)
        - opinion_classification: model, prompt, workers, timeout_seconds, labels (optional list of label IDs
          and/or label definitions; see ``resolve_label_spec``)
    """
    dataset = config["output_dir"]
    output_base_dir = config.get("_output_base_dir", "outputs")
    step_config = config["opinion_classification"]
    model = step_config["model"]
    workers = int(step_config.get("workers") or 1)
    # LLM を呼ぶ前に、ラベルの指定とプロンプトを確定させる（誤りはここで止める）
    label_ids, definitions = resolve_label_spec(step_config.get("labels"))
    prompt = resolve_classification_prompt(step_config.get("prompt"), label_ids, definitions)
    timeout_seconds = resolve_timeout(step_config.get("timeout_seconds"))
    user_api_key = config.get("user_api_key") or os.getenv("USER_API_KEY")

    if "provider" not in config:
        raise RuntimeError("provider is not set")
    provider = config["provider"]

    # 失敗したときに前回の結果（古い arg-id のラベル）が集計へ混ざらないよう、先に消しておく
    for filename in (CLASSIFICATIONS_FILENAME, SUMMARY_FILENAME):
        stale_path = f"{output_base_dir}/{dataset}/{filename}"
        if os.path.exists(stale_path):
            os.remove(stale_path)

    arguments = pl.read_csv(f"{output_base_dir}/{dataset}/args.csv", infer_schema_length=0)
    arg_ids = [str(value) for value in arguments["arg-id"].to_list()]
    texts = [str(value) for value in arguments["argument"].to_list()]
    update_progress(config, total=len(arg_ids))

    # 全件を 1 つのプール（workers 本）で回す（バッチの最も遅い 1 件を待たない）
    rows = classify_batch(
        arg_ids,
        texts,
        prompt,
        label_ids,
        model,
        workers,
        provider,
        config.get("local_llm_address"),
        config,
        timeout_seconds,
        user_api_key,
        on_progress=lambda count: update_progress(config, incr=count),
    )

    write_classifications(f"{output_base_dir}/{dataset}/{CLASSIFICATIONS_FILENAME}", arg_ids, rows, label_ids)
    summary = build_summary(rows, label_ids, provider=provider, model=model, definitions=definitions)
    with open(f"{output_base_dir}/{dataset}/{SUMMARY_FILENAME}", "w", encoding="utf-8") as file:
        json.dump(summary, file, ensure_ascii=False, indent=2)
