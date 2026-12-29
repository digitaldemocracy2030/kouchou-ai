"""Anthropic（Claude）の Messages API へのチャット要求。

Claude は抽出・ラベル・要約などのチャットだけに使う。Anthropic には埋め込みの API が無いので、埋め込みは
手元のモデル（is_embedded_at_local）で計算する。SDK は任意の依存（extra の anthropic）なので、使う時に import する。
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
from typing import Any

from pydantic import BaseModel, ValidationError

from analysis_core.services.llm import LLMMalformedResponseError, LLMSafetyBlockError, _unwrap_openai_json_schema

# 応答 1 件の出力の上限。Claude は既定で思考が有効で、思考のトークンもこの上限に含まれる
MAX_OUTPUT_TOKENS = 16000

INSTALL_COMMAND = "pip install 'kouchou-ai-analysis-core[anthropic,embeddings,clustering]'"
MISSING_SDK_MESSAGE = f"provider に anthropic を使うには anthropic の SDK が必要です。{INSTALL_COMMAND} を実行してください"
MISSING_KEY_MESSAGE = (
    "ANTHROPIC_API_KEY が設定されていません。.env か環境変数に Anthropic の API キーを設定してください"
)
REJECTED_REQUEST_HINT = "Anthropic のクレジット残高と、Claude Console で設定した利用上限も確認してください。"

_http_client: Any = None
_http_client_lock = threading.Lock()


def _import_sdk():
    try:
        import anthropic
    except ModuleNotFoundError as error:
        raise RuntimeError(MISSING_SDK_MESSAGE) from error
    return anthropic


def _resolve_api_key(user_api_key: str | None) -> str:
    api_key = user_api_key or os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(MISSING_KEY_MESSAGE)
    return api_key


def validate_anthropic_credentials(user_api_key: str | None = None) -> None:
    """SDK と API キーがあるか。無ければ直し方を書いた RuntimeError にする。"""
    _import_sdk()
    _resolve_api_key(user_api_key)


def validate_anthropic_embedding(is_embedded_at_local: bool) -> None:
    """埋め込みを手元で計算できるか。抽出の課金が終わった後の埋め込みの工程で失敗しないよう、開始時に確かめる。"""
    if not is_embedded_at_local:
        raise RuntimeError(
            "Anthropic には埋め込みの API がありません。設定ファイルで is_embedded_at_local を true にしてください"
        )
    if not _is_installed("sentence_transformers"):
        raise RuntimeError(f"手元で埋め込みを計算するための依存がありません。{INSTALL_COMMAND} を実行してください")


def _is_installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def validate_anthropic_models(models: dict[str, Any]) -> None:
    """設定の項目名 → モデル名。Claude 以外のモデル（省略時の既定の GPT など）が残っていれば止める。"""
    wrong = {name: model for name, model in models.items() if not str(model or "").startswith("claude-")}
    if wrong:
        details = "、".join(f"{name}: {model}" for name, model in wrong.items())
        raise RuntimeError(
            "provider が anthropic の時は、Claude のモデル ID（例: claude-haiku-5-5）を指定してください。"
            f"Claude 以外になっている項目: {details}"
        )


def _on_response(response: Any) -> None:
    if response.status_code == 429:
        # 送り直しは call_with_rate_limit だけが行う。SDK はこのヘッダを見て再試行しない
        response.headers["x-should-retry"] = "false"


def _shared_http_client(anthropic: Any) -> Any:
    """Anthropic の要求に使う HTTP クライアント（プロセスで 1 つ）。

    この SDK は httpx ではなく httpx2 を使うので、rate_limit.chat_http_client とは共有できない。
    """
    global _http_client
    with _http_client_lock:
        if _http_client is None:
            _http_client = anthropic.DefaultHttpxClient(event_hooks={"response": [_on_response]})
        return _http_client


def _token_usage(response: Any) -> tuple[int, int, int]:
    usage = response.usage
    token_input = (
        (usage.input_tokens or 0) + (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
    )
    token_output = usage.output_tokens or 0
    return token_input, token_output, token_input + token_output


def _build_payload(
    anthropic: Any,
    messages: list[dict],
    model: str,
    is_json: bool,
    json_schema: dict | type[BaseModel] | None,
    timeout_seconds: int,
) -> dict[str, Any]:
    # temperature と seed は送らない（今の Claude は temperature を受け付けず、seed は API に無い）
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "messages": [message for message in messages if message["role"] != "system"],
        "timeout": timeout_seconds,
    }
    system = "\n\n".join(message["content"] for message in messages if message["role"] == "system")
    if system:
        payload["system"] = system
    schema = _unwrap_openai_json_schema(json_schema) if isinstance(json_schema, dict) else json_schema
    if schema is not None:
        payload["output_config"] = {
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
        }
    elif is_json or json_schema is not None:
        raise ValueError("Anthropic で JSON の応答を受け取るには JSON スキーマの指定が必要です")
    return payload


def request_to_anthropic(
    messages: list[dict],
    model: str,
    is_json: bool,
    json_schema: dict | type[BaseModel] | None,
    user_api_key: str | None,
    timeout_seconds: int,
) -> tuple[str, int, int, int]:
    """Claude に送り、応答の本文とトークン使用量（入力・出力・合計）を返す。

    429 の送り直しは request_to_chat_ai（services/rate_limit.py）だけが行う。混雑（529）・5xx・接続エラーは
    SDK の既定の再試行に任せる。
    """
    anthropic = _import_sdk()
    api_key = _resolve_api_key(user_api_key)
    client = anthropic.Anthropic(api_key=api_key, http_client=_shared_http_client(anthropic))
    payload = _build_payload(anthropic, messages, model, is_json, json_schema, timeout_seconds)
    try:
        response = client.messages.create(**payload)
    except (anthropic.BadRequestError, anthropic.PaymentRequiredError) as error:
        # エラーの文面は、呼び出し側が秘密情報を伏せてログに出す
        logging.error("Anthropic の API が要求を受け付けませんでした（HTTP %d）。%s", error.status_code, REJECTED_REQUEST_HINT)
        raise

    usage = _token_usage(response)
    # 本文より先に止まった理由を見る。拒否・途中切れでも、途中までの本文が入っていることがある
    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None) or "unknown"
        raise LLMSafetyBlockError(f"Anthropic: the request was declined (stop_reason=refusal, category={category})")
    if response.stop_reason in ("max_tokens", "model_context_window_exceeded", "schema_enforcement_failed"):
        raise LLMMalformedResponseError(f"Anthropic: no usable output (stop_reason={response.stop_reason})", usage)
    if response.stop_reason != "end_turn":
        raise ValueError(f"Anthropic: unexpected stop_reason: {response.stop_reason}")

    # 思考のブロックが先に来るので、最後の text ブロックを読む
    text = next((block.text for block in reversed(response.content) if block.type == "text"), None)
    if not text:
        raise LLMMalformedResponseError("Anthropic: the response has no text", usage)
    if isinstance(json_schema, type):
        try:
            json_schema.model_validate_json(text)
        except ValidationError as error:
            error.usage = usage  # 課金済みなので、呼び出し側が集計に入れる（token_usage_of_rejected_response）
            raise
    return text, *usage
