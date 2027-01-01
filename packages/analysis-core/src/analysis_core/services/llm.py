import json
import logging
import os
import random
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import openai
from openai import AzureOpenAI, OpenAI
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice
from pydantic import BaseModel, ValidationError

from analysis_core.config import DEFAULT_CHAT_MODEL
from analysis_core.env_file import load_env_file
from analysis_core.services.azure_hint import CHAT_ENV_PREFIX, EMBEDDING_ENV_PREFIX, log_azure_config_hint
from analysis_core.services.error_summary import redact_secrets
from analysis_core.services.rate_limit import call_with_rate_limit, chat_http_client
from analysis_core.services.timeouts import DEFAULT_REQUEST_TIMEOUT_SECONDS, openai_flex_timeout_from_env

try:  # Optional dependency
    from google import genai
    from google.genai import errors as genai_errors
except (ModuleNotFoundError, ImportError):  # pragma: no cover - library might be unavailable in tests
    genai = None
    genai_errors = None

# Load environment variables from .env file if present
# Look in current directory first, then parent directories
load_env_file()

# SDK の応答の型は、最初に使われたときに組み立てられる（defer_build）。この組み立ては並列に行えず、
# 複数のスレッドが同時に最初の応答を受け取ると、構造化出力の parse が作りかけの型で応答を書き出し、
# message.content などが None になる。正しい応答なのに抽出の失敗になり、分析全体が止まるので、
# スレッドを使い始める前（import 時）に組み立てておく。
for _response_type in (ChatCompletionMessage, Choice, ChatCompletion):
    _response_type.model_rebuild()


# Flex Processing (https://developers.openai.com/api/docs/guides/flex-processing)
# は GPT-5 / GPT-6 系の主要モデルと o3 / o4-mini で利用できる。
# モデル名の "-" 区切りトークンにこれらが含まれる派生モデルは Flex 非対応として扱う。
_OPENAI_FLEX_EXCLUDED_TOKENS = frozenset(
    {"pro", "chat", "codex", "realtime", "audio", "search", "transcribe", "tts", "image"}
)
_OPENAI_FLEX_EXACT_MODELS = frozenset({"o3", "o4-mini"})
# Flex のリソース不足を表す 429 のエラーコード。現在の公式ガイドは flex_unavailable と書く
# (https://developers.openai.com/api/docs/guides/flex-processing#resource-unavailable-errors)。
# 以前の名前 resource_unavailable も受け付ける。
_OPENAI_FLEX_UNAVAILABLE_CODES = frozenset({"flex_unavailable", "resource_unavailable"})


class LLMResponseBlockedError(ValueError):
    """モデルが応答を拒否した・安全フィルタに止められたなどで、応答本文が得られなかった。

    抽出・ラベル生成・意見分類は失敗を例外の型名で記録するので、形式不正の ValueError と
    区別できる専用の型にする。拒否の文面などの応答本文はメッセージに入れない。
    """


class LLMRefusalError(LLMResponseBlockedError):
    """モデルが回答を拒否した（OpenAI 系の message.refusal、または拒否だけを書いた JSON の本文）。"""


class LLMSafetyBlockError(LLMResponseBlockedError):
    """プロバイダの安全・コンテンツフィルタで入力または応答が止められた。"""


class GeminiRateLimitError(RuntimeError):
    """Gemini の利用上限（429）が、送り直しても解けなかった。

    抽出の失敗理由は例外の型名から引くので、ほかの RuntimeError と区別できる専用の型にする。
    """


class LLMMalformedResponseError(ValueError):
    """課金済みの応答を受け取ったが、途中で切れた・スキーマに合わないなどで使えなかった。

    送り直せば直ることがあるので、抽出とラベル生成は同じ要求を決まった回数まで送り直す。
    """

    def __init__(self, message: str, usage: tuple[int, int, int]) -> None:
        super().__init__(message)
        self.usage = usage  # 入力・出力・合計。token_usage_of_rejected_response で読む


# Gemini で応答本文が無いまま止まる finish_reason
_GEMINI_BLOCK_REASONS = frozenset({"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"})
# Gemini で入力が止められたときの block_reason（BLOCKED_REASON_UNSPECIFIED 以外）
_GEMINI_PROMPT_BLOCK_REASONS = frozenset({"SAFETY", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "IMAGE_SAFETY"})


def _enum_name(value: Any) -> str | None:
    """SDK の enum（str 継承）や文字列から名前を取り出す。それ以外は None。"""
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    return value if isinstance(value, str) else None


def _raise_if_openai_response_blocked(response: Any, provider_label: str) -> None:
    """OpenAI 互換の応答で、拒否・コンテンツフィルタによって本文が無い場合に専用の例外にする。"""
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        return
    choice = choices[0]
    message = getattr(choice, "message", None)
    if isinstance(getattr(message, "refusal", None), str) and message.refusal:
        raise LLMRefusalError(f"{provider_label}: the model refused to answer (message.refusal is set)")
    if getattr(choice, "finish_reason", None) == "content_filter" and not getattr(message, "content", None):
        raise _response_blocked_error(provider_label)


def raise_if_json_refusal(data: Any) -> None:
    """本文の JSON が拒否だけを伝えるもの（{"error": "..."} や {"refusal": "..."}）なら LLMRefusalError にする。

    構造化出力（parse）を使わない経路では、拒否が JSON の形の本文で返ることがある。ほかのキーが混ざるもの、
    値がすべて空のもの、空の {} は、拒否と言い切れないので何もしない。
    """
    if not isinstance(data, dict) or not data.keys() <= {"error", "refusal"}:
        return
    if any(value.strip() if isinstance(value, str) else value for value in data.values()):
        raise LLMRefusalError("the model refused to answer (the JSON response has only error / refusal)")


def _response_blocked_error(provider_label: str) -> LLMSafetyBlockError:
    """応答がコンテンツフィルタで止められた（finish_reason=content_filter）ときの例外。

    構造化出力（parse）の経路では、SDK が応答を返す前に ContentFilterFinishReasonError を送出するので、
    呼び出し側でもこれに変換する。
    """
    return LLMSafetyBlockError(f"{provider_label}: the response was blocked (finish_reason=content_filter)")


def _raise_if_prompt_blocked(error: openai.BadRequestError, provider_label: str) -> None:
    """入力がコンテンツフィルタに止められた 400（code=content_filter）を LLMSafetyBlockError にする。

    Azure OpenAI は入力が既定のフィルタ（Hate などの severity medium 以上）に当たると、応答ではなく
    400 を返す。他の 400（モデル名・パラメータの誤り）と違って回答ごとに決まる拒否なので、型で区別する。
    """
    if getattr(error, "code", None) != "content_filter":
        return
    body = error.body if isinstance(error.body, dict) else {}
    result = (body.get("innererror") or {}).get("content_filter_result") or {}
    categories = sorted(name for name, value in result.items() if isinstance(value, dict) and value.get("filtered"))
    raise LLMSafetyBlockError(
        f"{provider_label}: the prompt was blocked by the content filter ({', '.join(categories) or 'unknown'})"
    ) from error


def _raise_if_gemini_response_blocked(response: Any) -> None:
    """Gemini で入力・応答が安全ブロックなどで止められ、本文が無い場合に専用の例外にする。"""
    feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(feedback, "block_reason", None) if feedback is not None else None
    if _enum_name(block_reason) in _GEMINI_PROMPT_BLOCK_REASONS:
        raise LLMSafetyBlockError(f"Gemini: the prompt was blocked (block_reason={_enum_name(block_reason)})")
    candidates = getattr(response, "candidates", None)
    if not isinstance(candidates, list) or not candidates:
        return
    candidate = candidates[0]
    finish_reason = getattr(candidate, "finish_reason", None)
    if _enum_name(finish_reason) not in _GEMINI_BLOCK_REASONS:
        return
    content = getattr(candidate, "content", None)
    if not (getattr(content, "parts", None) if content is not None else None):
        raise LLMSafetyBlockError(f"Gemini: the response was blocked (finish_reason={_enum_name(finish_reason)})")


def _normalize_model_name(model: str | None) -> str:
    return (model or "").strip().lower()


def _is_openai_reasoning_model(model: str | None) -> bool:
    """GPT-5/6 系および o 系の推論モデルは temperature の指定を受け付けない。"""
    normalized = _normalize_model_name(model)
    return normalized.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))


def _is_azure_reasoning_deployment(deployment: str | None) -> bool:
    """Azure のチャットデプロイが推論モデル（temperature を受け付けない）かどうか

    Azure のデプロイ名は管理者が自由に付けるので、モデル名と一致するとは限らない。
    1. AZURE_CHATCOMPLETION_REASONING が true / false なら、それに従う（明示指定）
    2. そうでなければ、AZURE_CHATCOMPLETION_MODEL_NAME（実モデル名）とデプロイ名の
       どちらかが推論モデル名なら推論モデルとみなす

    推論モデルに temperature=0 を送ると 400 になるが、通常モデルから temperature を外しても
    決定性が下がるだけで失敗はしない。MODEL_NAME に表示名（例: 'Azure GPT-5 mini'）が入っている
    既存環境もあるので、どちらか一方でも推論モデルに見えれば外す側に倒す。
    推論モデルに見えるデプロイ名で通常モデルを使う場合は REASONING=false を明示する。
    """
    override = (os.getenv("AZURE_CHATCOMPLETION_REASONING") or "").strip().lower()
    if override in {"1", "true", "on", "yes"}:
        return True
    if override in {"0", "false", "off", "no"}:
        return False
    if override and override != "auto":
        logging.warning(
            f"AZURE_CHATCOMPLETION_REASONING={override!r} は解釈できないため、モデル名から自動判定します"
            "（true / false / auto のいずれかを指定してください）"
        )

    model_name = os.getenv("AZURE_CHATCOMPLETION_MODEL_NAME")
    return _is_openai_reasoning_model(model_name) or _is_openai_reasoning_model(deployment)


def _model_supports_openai_flex(model: str | None) -> bool:
    normalized = _normalize_model_name(model)
    if not normalized:
        return False
    if normalized in _OPENAI_FLEX_EXACT_MODELS:
        return True
    if not normalized.startswith(("gpt-5", "gpt-6")):
        return False
    tokens = normalized.split("-")
    return not any(token in _OPENAI_FLEX_EXCLUDED_TOKENS for token in tokens)


def _should_use_openai_flex(model: str | None) -> bool:
    """Flex Processing を使うかどうか。OPENAI_USE_FLEX で明示的に上書きできる。"""
    override = os.getenv("OPENAI_USE_FLEX")
    if override is not None:
        normalized = override.strip().lower()
        if normalized in {"0", "false", "off", "disabled"}:
            return False
        if normalized in {"1", "true", "on", "enabled"}:
            return True

    return _model_supports_openai_flex(model)


def _openai_flex_timeout_seconds(timeout_seconds: int) -> int:
    """Flex 利用時のタイムアウト。通常のタイムアウトと OPENAI_FLEX_TIMEOUT_SECONDS の大きい方を使う。

    不正な値は起動時の validate_api_keys で変数名つきのエラーにして止める。
    """
    return max(timeout_seconds, openai_flex_timeout_from_env())


def _is_openai_flex_unavailable(error: openai.RateLimitError) -> bool:
    """Flex のリソース不足 (429 flex_unavailable) か。通常の rate limit / quota 超過とは区別する。"""
    return getattr(error, "code", None) in _OPENAI_FLEX_UNAVAILABLE_CODES


def _parse_structured_completion(client: OpenAI | AzureOpenAI, payload: dict[str, Any]):
    """構造化出力（beta.chat.completions.parse）を送る。検証で弾かれた応答の usage も失わない。

    SDK はスキーマに合わない応答を、completion を付けずに ValidationError で弾く。応答は課金済みなので、
    生の応答を受け取ってから parse し、ValidationError に usage（入力・出力・合計）を持たせて送出する。
    呼び出し側は token_usage_of_rejected_response で読む。
    """
    raw_response = client.beta.chat.completions.with_raw_response.parse(**payload)
    try:
        return raw_response.parse()
    except ValidationError as e:
        e.usage = _extract_raw_token_usage(raw_response)
        raise


def token_usage_of_rejected_response(error: Exception) -> tuple[int, int, int]:
    """受け取った後に弾かれた応答の、課金済みのトークン数（入力・出力・合計）。取れなければ 0。

    - 構造化出力の検証で弾かれた ValidationError：_parse_structured_completion が付けた usage
    - 途中切れの LengthFinishReasonError：SDK が付けた completion.usage
    - LLMMalformedResponseError：作る時に渡した usage
    """
    usage = getattr(error, "usage", None)
    if isinstance(usage, tuple) and len(usage) == 3:
        return usage
    usage = getattr(getattr(error, "completion", None), "usage", None)
    if usage is None:
        return 0, 0, 0
    return usage.prompt_tokens or 0, usage.completion_tokens or 0, usage.total_tokens or 0


# 429 の送り直しは request_to_chat_ai（services/rate_limit.py）だけが行う
def _send_openai_chat_request(client: OpenAI, payload: dict[str, Any], use_pydantic: bool):
    """同じ service_tier のまま rate limit をリトライする。tier の切り替えは呼び出し側で行う。"""
    if use_pydantic:
        # Use beta.chat.completions.parse for Pydantic BaseModel
        return _parse_structured_completion(client, payload)
    return client.chat.completions.create(**payload)


def _build_openai_chat_payload(
    model: str,
    messages: list[dict],
    timeout_seconds: int,
    response_format: Any | None,
    allow_flex: bool = True,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "n": 1,
        "seed": 0,
        "timeout": timeout_seconds,
    }
    if not _is_openai_reasoning_model(model):
        payload["temperature"] = 0
    if response_format is not None:
        payload["response_format"] = response_format
    if _should_use_openai_flex(model):
        if allow_flex:
            payload["service_tier"] = "flex"
            payload["timeout"] = _openai_flex_timeout_seconds(timeout_seconds)
        else:
            # 未指定（auto）だとプロジェクトの設定で Flex になり得るので、標準処理を明示する
            payload["service_tier"] = "default"
    return payload


def request_to_openai(
    messages: list[dict],
    model: str = DEFAULT_CHAT_MODEL,
    is_json: bool = False,
    json_schema: dict | type[BaseModel] | None = None,
    user_api_key: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    allow_flex: bool = True,
) -> tuple[str, int, int, int]:  # 戻り値を文字列とトークン使用量(入力・出力・合計)のタプルに変更
    openai.api_type = "openai"
    token_usage_input = 0  # 入力トークン使用量を追跡する変数
    token_usage_output = 0  # 出力トークン使用量を追跡する変数
    token_usage_total = 0  # 合計トークン使用量を追跡する変数

    client = (
        OpenAI(api_key=user_api_key, http_client=chat_http_client())
        if user_api_key
        else OpenAI(http_client=chat_http_client())
    )

    use_pydantic = isinstance(json_schema, type) and issubclass(json_schema, BaseModel)
    if use_pydantic:
        response_format = json_schema
    else:
        response_format = {"type": "json_object"} if is_json else None
        if json_schema:  # 両方有効化されていたら、json_schemaを優先
            response_format = json_schema

    payload = _build_openai_chat_payload(model, messages, timeout_seconds, response_format, allow_flex)

    try:
        try:
            response = _send_openai_chat_request(client, payload, use_pydantic)
        except openai.RateLimitError as e:
            if payload.get("service_tier") != "flex" or not _is_openai_flex_unavailable(e):
                raise
            # Flex はリソース不足時に 429 (flex_unavailable) を返し、課金されない。
            # "auto" は自動選択で再び Flex になり得るため、"default" で標準処理を明示する。
            # 以降のリトライは標準処理のみで行い、Flex を叩き直さない。
            logging.warning(
                f"OpenAI Flex processing unavailable, falling back to standard tier: {redact_secrets(str(e), (user_api_key,))}"
            )
            fallback_payload = {**payload, "service_tier": "default", "timeout": timeout_seconds}
            response = _send_openai_chat_request(client, fallback_payload, use_pydantic)

        if hasattr(response, "usage") and response.usage:
            token_usage_input = response.usage.prompt_tokens or 0
            token_usage_output = response.usage.completion_tokens or 0
            token_usage_total = response.usage.total_tokens or 0

        _raise_if_openai_response_blocked(response, "OpenAI")
        return response.choices[0].message.content, token_usage_input, token_usage_output, token_usage_total
    except openai.RateLimitError as e:
        logging.warning(f"OpenAI API rate limit hit: {redact_secrets(str(e), (user_api_key,))}")
        raise
    except openai.AuthenticationError as e:
        logging.error(f"OpenAI API authentication error: {redact_secrets(str(e), (user_api_key,))}")
        raise
    except openai.BadRequestError as e:
        logging.error(f"OpenAI API bad request error: {redact_secrets(str(e), (user_api_key,))}")
        _raise_if_prompt_blocked(e, "OpenAI")
        raise
    except openai.ContentFilterFinishReasonError as e:
        raise _response_blocked_error("OpenAI") from e


# 429 の送り直しは request_to_chat_ai（services/rate_limit.py）だけが行う
def request_to_azure_chatcompletion(
    messages: list[dict],
    is_json: bool = False,
    json_schema: dict | type[BaseModel] | None = None,
    user_api_key: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
) -> tuple[str, int, int, int]:  # 戻り値を文字列とトークン使用量(入力・出力・合計)のタプルに変更
    azure_endpoint = os.getenv("AZURE_CHATCOMPLETION_ENDPOINT")
    deployment = os.getenv("AZURE_CHATCOMPLETION_DEPLOYMENT_NAME")
    api_key = user_api_key or os.getenv("AZURE_CHATCOMPLETION_API_KEY")
    api_version = os.getenv("AZURE_CHATCOMPLETION_VERSION")

    missing_vars = []
    if not azure_endpoint:
        missing_vars.append("AZURE_CHATCOMPLETION_ENDPOINT")
    if not deployment:
        missing_vars.append("AZURE_CHATCOMPLETION_DEPLOYMENT_NAME")
    if not api_key:
        missing_vars.append("AZURE_CHATCOMPLETION_API_KEY")
    if not api_version:
        missing_vars.append("AZURE_CHATCOMPLETION_VERSION")

    if missing_vars:
        raise RuntimeError(
            f"Azure OpenAI environment variables not set: {', '.join(missing_vars)}. "
            f"Note: Use AZURE_CHATCOMPLETION_* variables, not AZURE_OPENAI_*. "
            f"See .env.example for correct variable names."
        )

    token_usage_input = 0  # 入力トークン使用量を追跡する変数
    token_usage_output = 0  # 出力トークン使用量を追跡する変数
    token_usage_total = 0  # 合計トークン使用量を追跡する変数

    client = AzureOpenAI(
        api_version=api_version,
        azure_endpoint=azure_endpoint,
        api_key=api_key,
        http_client=chat_http_client(),
    )
    # Set response format based on parameters

    try:
        if isinstance(json_schema, type) and issubclass(json_schema, BaseModel):
            # Use beta.chat.completions.create for Pydantic BaseModel (Azure)
            parse_kwargs: dict[str, Any] = {
                "model": deployment,
                "messages": messages,
                "n": 1,
                "seed": 0,
                "response_format": json_schema,
                "timeout": timeout_seconds,
            }
            # 推論モデル(o系/GPT-5,6系)は temperature 指定を拒否するため外す。
            # 判定は明示指定、なければ実モデル名・デプロイ名のどちらかが推論モデル名か。
            if not _is_azure_reasoning_deployment(deployment):
                parse_kwargs["temperature"] = 0
            response = _parse_structured_completion(client, parse_kwargs)
            if hasattr(response, "usage") and response.usage:
                token_usage_input = response.usage.prompt_tokens or 0
                token_usage_output = response.usage.completion_tokens or 0
                token_usage_total = response.usage.total_tokens or 0
            _raise_if_openai_response_blocked(response, "Azure OpenAI")
            parsed_message = response.choices[0].message.parsed
            if parsed_message is None:
                finish_reason = getattr(response.choices[0], "finish_reason", None)
                raise ValueError(
                    f"Azure OpenAI: the structured response has no parsed content (finish_reason={finish_reason})"
                )
            return (
                parsed_message.model_dump(),
                token_usage_input,
                token_usage_output,
                token_usage_total,
            )
        else:
            response_format = None
            if is_json:
                response_format = {"type": "json_object"}
            if json_schema:  # 両方有効化されていたら、json_schemaを優先
                response_format = json_schema

            payload = {
                "model": deployment,
                "messages": messages,
                "n": 1,
                "seed": 0,
                "timeout": timeout_seconds,
            }
            # 推論モデル(o系/GPT-5,6系)は temperature 指定を拒否するため外す。
            # 判定は明示指定、なければ実モデル名・デプロイ名のどちらかが推論モデル名か。
            if not _is_azure_reasoning_deployment(deployment):
                payload["temperature"] = 0
            if response_format:
                payload["response_format"] = response_format

            response = client.chat.completions.create(**payload)

            if hasattr(response, "usage") and response.usage:
                token_usage_input = response.usage.prompt_tokens or 0
                token_usage_output = response.usage.completion_tokens or 0
                token_usage_total = response.usage.total_tokens or 0

            _raise_if_openai_response_blocked(response, "Azure OpenAI")
            return response.choices[0].message.content, token_usage_input, token_usage_output, token_usage_total
    except openai.RateLimitError as e:
        logging.warning(f"OpenAI API rate limit hit: {redact_secrets(str(e), (api_key,))}")
        raise
    except openai.AuthenticationError as e:
        logging.error(f"OpenAI API authentication error: {redact_secrets(str(e), (api_key,))}")
        raise
    except openai.BadRequestError as e:
        logging.error(f"OpenAI API bad request error: {redact_secrets(str(e), (api_key,))}")
        _raise_if_prompt_blocked(e, "Azure OpenAI")
        log_azure_config_hint(e, CHAT_ENV_PREFIX)
        raise
    except (openai.NotFoundError, openai.APIConnectionError) as e:
        log_azure_config_hint(e, CHAT_ENV_PREFIX)
        raise
    except openai.ContentFilterFinishReasonError as e:
        raise _response_blocked_error("Azure OpenAI") from e


def request_to_gemini_chatcompletion(
    messages: list[dict],
    model: str = "gemini-3.5-flash-lite",
    is_json: bool = False,
    json_schema: dict | type[BaseModel] | None = None,
    user_api_key: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
) -> tuple[str, int, int, int]:
    token_usage_input = 0
    token_usage_output = 0
    token_usage_total = 0

    if genai is None or genai_errors is None:  # pragma: no cover - optional dependency
        raise RuntimeError("google-genai is required for Gemini provider")

    api_key = user_api_key or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set")

    client = genai.Client(api_key=api_key)

    system_instruction = "\n".join(m["content"] for m in messages if m.get("role") == "system") or None

    contents = []
    for m in messages:
        if m.get("role") == "system":
            continue
        role = "user" if m.get("role") == "user" else "model"
        contents.append({"role": role, "parts": [{"text": m.get("content", "")}]})

    def _remove_title_keys(obj: dict | list) -> dict | list:
        """Recursively remove `title` keys from JSON schema objects (non-destructive)."""
        if isinstance(obj, dict):
            return {k: _remove_title_keys(v) for k, v in obj.items() if k != "title"}
        if isinstance(obj, list):
            return [_remove_title_keys(item) for item in obj]
        return obj

    def _normalize_openai_response_format(schema: dict | None) -> tuple[dict | None, bool]:
        """
        OpenAIのresponse_formatをGemini用へ正規化する。
        戻り値: (raw_schema or None, json_mode_only_flag)
        - json_mode_only_flag=True のときは response_mime_typeのみを設定（スキーマ無しJSONモード）
        """
        if not isinstance(schema, dict):
            return None, False

        # OpenAI: {"type":"json_object"} → スキーマ無しの JSON モード
        if schema.get("type") == "json_object":
            return None, True

        # OpenAI: {"type": "json_schema", "json_schema": {...}} → 中の素スキーマを取り出す
        if schema.get("type") == "json_schema" and "json_schema" in schema:
            inner = schema["json_schema"]
            # OpenRouter等で {"json_schema": {"schema": {...}, "name": "...", "strict": ...}} の場合もあり得る
            if isinstance(inner, dict) and "schema" in inner:
                inner = inner["schema"]
            # 余計なメタ（name/strictなど）は落とす
            if isinstance(inner, dict):
                inner.pop("name", None)
                inner.pop("strict", None)
            return inner, False

        # 既に"素のスキーマ"が来ているケースはそのまま（後で title 削除）
        return schema, False

    config: dict[str, Any] = {}
    if system_instruction:
        config["system_instruction"] = system_instruction
    # google-genai の HttpOptions.timeout はミリ秒指定
    config["http_options"] = {"timeout": int(timeout_seconds * 1000)}

    # Pydantic → 素のJSONスキーマ化
    if isinstance(json_schema, type) and issubclass(json_schema, BaseModel):
        schema = json_schema.model_json_schema()
        schema = _remove_title_keys(schema)
        config["response_mime_type"] = "application/json"
        config["response_schema"] = schema

    # dict → OpenAIラッパーを剥がしてからセット
    elif isinstance(json_schema, dict):
        raw_schema, json_only = _normalize_openai_response_format(json_schema)
        config["response_mime_type"] = "application/json"
        if not json_only and raw_schema:
            schema = _remove_title_keys(raw_schema)
            config["response_schema"] = schema

    elif is_json:
        config["response_mime_type"] = "application/json"

    max_retries = 5
    base_wait = 8

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config if config else None,
            )
            usage = getattr(response, "usage_metadata", None)
            if usage:
                token_usage_input = getattr(usage, "prompt_token_count", 0) or 0
                # thinking トークンは出力単価で課金されるため出力トークンに含める
                token_usage_output = (getattr(usage, "candidates_token_count", 0) or 0) + (
                    getattr(usage, "thoughts_token_count", 0) or 0
                )
                token_usage_total = getattr(usage, "total_token_count", 0) or 0

            try:
                # candidates, prompt_feedback 等を安全にログ化
                cands = getattr(response, "candidates", None)
                finish_reasons = []
                safety = []
                if cands:
                    for _i, c in enumerate(cands):
                        fr = getattr(c, "finish_reason", None)
                        finish_reasons.append(fr)
                        sr = getattr(c, "safety_ratings", None)
                        if sr:
                            safety.append([getattr(r, "category", None) for r in sr])
                    logging.debug(
                        "[Gemini] Candidates=%d, finish_reasons=%s, safety_categories=%s",
                        len(cands),
                        finish_reasons,
                        safety,
                    )

                pf = getattr(response, "prompt_feedback", None)
                if pf:
                    try:
                        pf_dict = pf.to_dict() if hasattr(pf, "to_dict") else pf.__dict__
                    except Exception:
                        pf_dict = str(pf)
                    logging.debug("[Gemini] Prompt feedback=%s", pf_dict)
            except Exception as log_ex:
                logging.debug("[Gemini] Response meta logging failed: %s", log_ex)

            # 安全ブロックでは response.text が None になり、呼び出し側で形式不正と区別できなくなる
            _raise_if_gemini_response_blocked(response)
            text = response.text
            if isinstance(json_schema, type) and issubclass(json_schema, BaseModel):
                try:
                    parsed = json_schema.model_validate_json(text).model_dump()
                except Exception:  # pragma: no cover - validation error
                    parsed = text
                return (
                    parsed,
                    token_usage_input,
                    token_usage_output,
                    token_usage_total,
                )
            return text, token_usage_input, token_usage_output, token_usage_total
        except genai_errors.ClientError as e:
            error_code = getattr(e, "code", None)
            if error_code == 401:
                logging.error(f"Gemini API authentication error: {redact_secrets(str(e), (api_key,))}")
                raise
            if error_code == 400:
                logging.error(f"Gemini API bad request error: {redact_secrets(str(e), (api_key,))}")
                raise
            if error_code == 429:
                pass  # Handle rate limit below
            else:
                logging.error(f"Gemini API client error: {redact_secrets(str(e), (api_key,))}")
                raise
        except genai_errors.ServerError as e:
            logging.error(f"Gemini API server error: {redact_secrets(str(e), (api_key,))}")
            raise
        except Exception as e:
            error_code = getattr(e, "code", None)
            is_rate_limit = error_code == 429

            if not is_rate_limit:
                logging.error(f"Gemini API error: {redact_secrets(str(e), (api_key,))}")
                raise

        # Rate limit handling with exponential backoff
        # ジッターを含む指数バックオフ: base * 2^attempt * (0.5 ~ 1.5)
        jitter = 0.5 + random.random()  # 0.5 ~ 1.5 の範囲
        wait_time = min(int(base_wait * (2**attempt) * jitter), 60)

        if attempt >= max_retries - 1:
            logging.error(
                f"Gemini API rate limit exceeded repeatedly after {max_retries} attempts. "
                "Free tier allows 15 requests per minute per model. "
                "Consider upgrading to a paid plan."
            )
            raise GeminiRateLimitError("Gemini API rate limit exceeded after retries")
        logging.info(f"Rate limit hit, retrying after {wait_time} seconds (attempt {attempt + 1}/{max_retries})")
        time.sleep(wait_time)

    raise RuntimeError("Gemini API call failed after retries")


def resolve_local_llm_base_url(address: str) -> str:
    """`address` から OpenAI 互換ローカル LLM 用の base URL を組み立てる。

    対応する形式:
    - `"host:port"` または `"host"` → `"http://host:port/v1"` (Ollama / LM Studio のデフォルト想定)
    - `"scheme://host[:port][/path]"` → 渡された URL をそのまま base URL として扱い、
      末尾に `/v1` がなければ補う (社内 HTTPS OpenAI 互換ゲートウェイ用)
    """
    if "://" in address:
        base_url = address.rstrip("/")
        if not base_url.endswith("/v1"):
            base_url = base_url + "/v1"
        return base_url
    # 解析できないアドレスを黙って localhost:11434 に差し替えると、意図しないサーバーに
    # 接続したまま完走しうるため、呼び出し元にエラーとして伝える
    error = ValueError(f"Invalid local LLM address: {address!r} (expected 'host:port', 'host' or a URL)")
    try:
        parsed = urlsplit(f"//{address.strip().rstrip('/')}")
        port = parsed.port
    except ValueError as exc:
        raise error from exc
    host = parsed.hostname
    if not host or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise error
    if port is None:
        port = 11434  # デフォルトポート
    if ":" in host:  # IPv6 リテラルは角括弧で囲む
        host = f"[{host}]"
    return f"http://{host}:{port}/v1"


_resolve_local_llm_base_url = resolve_local_llm_base_url

_LOCAL_LLM_NO_API_KEY = "not-needed"  # Ollama / LM Studio は認証不要
_DEFAULT_PORTS = {"http": 80, "https": 443}
_warned_local_llm_key_without_allowlist = False


def _local_llm_base_url_identity(base_url: str) -> tuple:
    """base URL を比較用に正規化する（スキーム・ホストの大小文字、既定ポート、末尾の / を揃える）"""
    parts = urlsplit(base_url)
    scheme = parts.scheme.lower()
    port = parts.port or _DEFAULT_PORTS.get(scheme)
    return (
        scheme,
        parts.username,
        parts.password,
        (parts.hostname or "").lower(),
        port,
        parts.path.rstrip("/"),
        parts.query,
    )


def resolve_local_llm_api_key(base_url: str) -> str:
    """`base_url`（resolve_local_llm_base_url の結果）へ送る API キーを返す

    LOCAL_LLM_API_KEY は認証付きの OpenAI 互換ゲートウェイ向けの鍵。LOCAL_LLM_ALLOWED_BASE_URLS
    （カンマ区切り。`address` と同じ形式で書ける）に一致する接続先にだけ付け、それ以外には
    `"not-needed"` を送る。管理画面のモデル一覧は入力途中のアドレスでも自動取得するので、
    打ち間違えた接続先へ鍵を送らないようにする。許可リストが空なら従来どおりどの接続先にも付ける。
    モデル一覧・接続確認・パイプライン（チャット・埋め込み）のすべてがこの判定を使う。
    """
    global _warned_local_llm_key_without_allowlist

    api_key = os.environ.get("LOCAL_LLM_API_KEY") or ""
    if not api_key:
        return _LOCAL_LLM_NO_API_KEY

    raw_allowlist = os.environ.get("LOCAL_LLM_ALLOWED_BASE_URLS", "")
    entries = [entry.strip() for entry in raw_allowlist.split(",") if entry.strip()]
    if not raw_allowlist.strip():
        if not _warned_local_llm_key_without_allowlist:
            _warned_local_llm_key_without_allowlist = True
            logging.warning(
                "LOCAL_LLM_API_KEY is set but LOCAL_LLM_ALLOWED_BASE_URLS is empty; "
                "the key is sent to any local LLM address. Set LOCAL_LLM_ALLOWED_BASE_URLS "
                "to the gateway base URL(s) to restrict it."
            )
        return api_key

    try:
        target = _local_llm_base_url_identity(base_url)
    except ValueError:
        return _LOCAL_LLM_NO_API_KEY
    for index, entry in enumerate(entries):
        try:
            allowed = _local_llm_base_url_identity(resolve_local_llm_base_url(entry))
        except ValueError:
            # 項目に認証情報が含まれうるので、値そのものはログに出さない
            logging.warning("Ignoring an invalid entry (#%d) in LOCAL_LLM_ALLOWED_BASE_URLS", index + 1)
            continue
        if allowed == target:
            return api_key
    return _LOCAL_LLM_NO_API_KEY


def _to_strict_json_schema(schema: Any) -> Any:
    """pydantic のスキーマを、OpenAI の strict 構造化出力が受け付ける形に直したコピーを返す

    strict:true では、すべての object に additionalProperties:false が要り、properties のキーは
    すべて required に入っていなければならない（openai SDK の parse が内部で行う変換と同じ規則）。
    pydantic の model_json_schema() はこれを出さないので、$defs の中も含めて再帰的に補う。
    SDK の変換関数は private API なので使わない。
    """
    if isinstance(schema, list):
        return [_to_strict_json_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema

    strict = {key: _to_strict_json_schema(value) for key, value in schema.items()}
    for key in ("properties", "$defs", "definitions"):
        # 名前→スキーマの対応表は、キーそのものをスキーマのキーワードとして扱わない
        if isinstance(schema.get(key), dict):
            strict[key] = {name: _to_strict_json_schema(child) for name, child in schema[key].items()}
    if strict.get("type") == "object" or isinstance(strict.get("properties"), dict):
        # dict[str, X] のように additionalProperties にスキーマが入っている場合は触らない
        strict.setdefault("additionalProperties", False)
        properties = strict.get("properties")
        if isinstance(properties, dict):
            strict["required"] = list(properties)
    return strict


def local_llm_reasoning_effort() -> str | None:
    """LocalLLM に送る reasoning_effort（環境変数 LOCAL_LLM_REASONING_EFFORT）。未設定・空なら送らない。

    gemma-4 などの思考型モデルは、OpenAI 互換の窓口でも既定で思考してから答えるので、CPU では
    1 件あたり 3 倍ほど時間がかかる（#471）。`none` を設定すると思考を止めて送る。Ollama と
    llama.cpp の llama-server は要求ごとの reasoning_effort を受け付ける。受け付けない接続先も
    あるので（値の種類は接続先とモデルで違う）、既定では何も送らない。
    """
    value = (os.environ.get("LOCAL_LLM_REASONING_EFFORT") or "").strip()
    return value or None


def request_to_local_llm(
    messages: list[dict],
    model: str,
    is_json: bool = False,
    json_schema: dict | type[BaseModel] | None = None,
    address: str = "localhost:11434",
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
) -> tuple[str, int, int, int]:  # 戻り値を文字列とトークン使用量(入力・出力・合計)のタプルに変更
    """ローカルLLM（OllamaやLM Studio）にリクエストを送信する関数

    OpenAI互換APIを使用して、指定されたアドレスのローカルLLMにリクエストを送信します。

    Args:
        messages: チャットメッセージのリスト
        model: 使用するモデル名
        is_json: JSONレスポンスを要求するかどうか
        json_schema: JSONスキーマ（Pydanticモデルまたは辞書）
        address: ローカルLLMのアドレス（例: `"127.0.0.1:1234"` または
            `"https://my-gateway.example.com"` のような OpenAI 互換 URL）

    Returns:
        LLMからのレスポンスとトークン使用量(入力・出力・合計)のタプル
    """
    token_usage_input = 0  # 入力トークン使用量を追跡する変数
    token_usage_output = 0  # 出力トークン使用量を追跡する変数
    token_usage_total = 0  # 合計トークン使用量を追跡する変数

    base_url = _resolve_local_llm_base_url(address)
    api_key = resolve_local_llm_api_key(base_url)

    try:
        client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            http_client=chat_http_client(),
        )

        response_format = None
        if is_json:
            response_format = {"type": "json_object"}
        if json_schema and isinstance(json_schema, dict):
            response_format = json_schema
        if json_schema and isinstance(json_schema, type) and issubclass(json_schema, BaseModel):
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": json_schema.__name__,
                    "strict": True,  # ← スキーマ逸脱を弾く
                    # 社内ゲートウェイ経由で OpenAI / Azure の strict 検証に中継されても 400 にならない形にする
                    "schema": _to_strict_json_schema(json_schema.model_json_schema()),
                },
            }

        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "n": 1,
            "seed": 0,
            "timeout": timeout_seconds,
        }

        if response_format:
            payload["response_format"] = response_format
        reasoning_effort = local_llm_reasoning_effort()
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort

        response = client.chat.completions.create(**payload)

        if hasattr(response, "usage") and response.usage:
            token_usage_input = response.usage.prompt_tokens or 0
            token_usage_output = response.usage.completion_tokens or 0
            token_usage_total = response.usage.total_tokens or 0

        _raise_if_openai_response_blocked(response, "LocalLLM")
        return response.choices[0].message.content, token_usage_input, token_usage_output, token_usage_total
    except Exception as e:
        logging.error(
            f"LocalLLM API error: {redact_secrets(str(e))}, model:{model}, address:{address}, is_json:{is_json}, json_schema:{json_schema}, response_format:{response_format}"
        )
        raise


def request_to_chat_ai(
    messages: list[dict],
    model: str = DEFAULT_CHAT_MODEL,
    is_json: bool = False,
    json_schema: dict | type[BaseModel] | None = None,
    provider: str = "openai",
    local_llm_address: str | None = None,
    user_api_key: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    allow_flex: bool = True,
) -> tuple[str, int, int, int]:  # 戻り値を文字列とトークン使用量(入力・出力・合計)のタプルに変更
    """AIプロバイダーにチャットリクエストを送信する関数

    Args:
        messages: チャットメッセージのリスト
        model: 使用するモデル名
        is_json: JSONレスポンスを要求するかどうか
        json_schema: JSONスキーマ（Pydanticモデルまたは辞書）
        provider: 使用するプロバイダー（"openai", "azure", "local", "openrouter", "gemini", "anthropic"）
        local_llm_address: ローカルLLMのアドレス（provider="local"の場合のみ使用）
        allow_flex: OpenAI の Flex（安いが遅い処理）を使ってよいか。すぐ応答がほしい接続確認では False にする

    Returns:
        AIからのレスポンスとトークン使用量(入力・出力・合計)のタプル

    Note:
        - provider="openai": OpenAI APIを使用
        - provider="azure": Azure OpenAI APIを使用
        - provider="local": ローカルLLM（OllamaやLM Studio）を使用
        - provider="openrouter": OpenRouter APIを使用（OpenAIやGeminiのモデルにアクセス可能）
        - provider="gemini": Google Gemini APIを使用
        - provider="anthropic": Anthropic (Claude) APIを使用（埋め込みは無い）
        - 429（rate limit）は失敗として返さず、待って送り直す。同時に送る数もプロセス全体で自動で下げる
          （services/rate_limit.py）。Gemini は 429 を独自に送り直すので、この仕組みを通さない。
    """

    def dispatch():
        return _dispatch_chat_request(
            messages,
            model,
            is_json,
            json_schema,
            provider,
            local_llm_address,
            user_api_key,
            timeout_seconds,
            allow_flex,
        )

    if provider == "gemini":
        # 送り直しの最中に共通の枠を占有せず、OpenAI 互換の経路の 429 による一時停止にも巻き込まれないようにする
        return dispatch()
    return call_with_rate_limit(dispatch)


def _dispatch_chat_request(
    messages: list[dict],
    model: str,
    is_json: bool,
    json_schema: dict | type[BaseModel] | None,
    provider: str,
    local_llm_address: str | None,
    user_api_key: str | None,
    timeout_seconds: int,
    allow_flex: bool,
) -> tuple[str, int, int, int]:
    if provider == "azure":
        return request_to_azure_chatcompletion(messages, is_json, json_schema, user_api_key, timeout_seconds)
    elif provider == "openai":
        return request_to_openai(messages, model, is_json, json_schema, user_api_key, timeout_seconds, allow_flex)
    elif provider == "local":
        address = local_llm_address or "localhost:11434"
        return request_to_local_llm(messages, model, is_json, json_schema, address, timeout_seconds)
    elif provider == "gemini":
        return request_to_gemini_chatcompletion(messages, model, is_json, json_schema, user_api_key, timeout_seconds)
    elif provider == "openrouter":
        # OpenRouterのモデル名を直接使用
        return request_to_openrouter_chatcompletion(
            messages, model, is_json, json_schema, user_api_key, timeout_seconds
        )
    elif provider == "anthropic":
        from analysis_core.services.anthropic_chat import request_to_anthropic

        return request_to_anthropic(messages, model, is_json, json_schema, user_api_key, timeout_seconds)
    else:
        raise ValueError(f"Unknown provider: {provider}")


EMBDDING_MODELS = [
    "text-embedding-3-large",
    "text-embedding-3-small",
]


def _validate_model(model):
    if model not in EMBDDING_MODELS:
        raise RuntimeError(f"Invalid embedding model: {model}, available models: {EMBDDING_MODELS}")


def request_to_local_llm_embed(args, model, address="localhost:11434"):
    """ローカルLLM（OllamaやLM Studio）を使用して埋め込みを取得する関数

    OpenAI互換APIを使用して、指定されたアドレスのローカルLLMから埋め込みを取得します。

    Args:
        args: 埋め込みを取得するテキスト
        model: 使用するモデル名
        address: ローカルLLMのアドレス（例: `"127.0.0.1:1234"` または
            `"https://my-gateway.example.com"` のような OpenAI 互換 URL）

    Returns:
        埋め込みベクトルのリスト
    """
    base_url = _resolve_local_llm_base_url(address)
    api_key = resolve_local_llm_api_key(base_url)

    try:
        client = OpenAI(
            base_url=base_url,
            api_key=api_key,
        )

        response = client.embeddings.create(input=args, model=model)
        embeds = [item.embedding for item in response.data]
        return embeds
    except Exception as e:
        # 以前はここで別モデル (request_to_local_embed = sentence-transformers の
        # mpnet, 768 次元) へ暗黙に fallback していたが、これはバッチ単位で埋め込み
        # 次元を変えてしまう:
        #   - 一部バッチだけ失敗 → 次元が混在し、下流 hierarchical_clustering の
        #     np.asarray が ValueError(inhomogeneous shape) で落ちる（原因が追いにくい）
        #   - 全バッチ失敗 → 次元は揃うが、設定と異なるモデルで silent に完走する
        #     （wrong model のまま成果物が出る）
        # 黙ってモデルを swap せず、原因の分かる形で fail-fast する。サーバー内蔵の
        # 埋め込みモデルを使いたい場合は is_embedded_at_local を有効にすること。
        logging.error(f"LocalLLM embedding API error: {redact_secrets(str(e))}")
        raise RuntimeError(
            f"ローカルLLMの埋め込みAPI呼び出しに失敗しました (model={model!r}, address={address!r}): {e}. "
            "エンドポイント・モデル設定を確認してください。"
            "サーバー内蔵の埋め込みモデル(mpnet)を使う場合は is_embedded_at_local を有効にしてください。"
        ) from e


def request_to_embed(
    args,
    model,
    is_embedded_at_local=False,
    provider="openai",
    local_llm_address: str | None = None,
    user_api_key: str | None = None,
):
    if is_embedded_at_local:
        return request_to_local_embed(args)

    if provider == "azure":
        logging.info("request_to_azure_embed")
        return request_to_azure_embed(args, model, user_api_key)
    elif provider == "openai":
        logging.info("request_to_openai_embed")
        _validate_model(model)
        client = OpenAI(api_key=user_api_key) if user_api_key else OpenAI()
        response = client.embeddings.create(input=args, model=model)
        embeds = [item.embedding for item in response.data]
        return embeds
    elif provider == "gemini":
        logging.info("request_to_gemini_embed")
        # OpenAI名や未指定が来たら Gemini 既定に置き換える
        openai_aliases = {"text-embedding-3-large", "text-embedding-3-small"}
        resolved_model = model
        if not resolved_model or resolved_model in openai_aliases:
            resolved_model = "gemini-embedding-001"
        return request_to_gemini_embed(args, resolved_model, user_api_key)
    elif provider == "openrouter":
        raise NotImplementedError("OpenRouter embedding support is not implemented yet")
    elif provider == "anthropic":
        raise NotImplementedError("Anthropic has no embedding API. Enable is_embedded_at_local.")
    elif provider == "local":
        address = local_llm_address or "localhost:11434"
        return request_to_local_llm_embed(args, model, address)
    else:
        raise ValueError(f"Unknown provider: {provider}")


def extract_embedding_values(response: Any) -> list[float] | None:
    # 1) genai オブジェクト系
    emb_obj = getattr(response, "embedding", None)
    if emb_obj is not None:
        # オブジェクトに values 属性
        vals = getattr(emb_obj, "values", None)
        if isinstance(vals, list):
            return vals
        # ★ 追加: 直接リストのケース（embedding がそのまま list）
        if isinstance(emb_obj, list):
            return emb_obj

    # 1b) google-genai (>=1.0) の EmbedContentResponse は .embedding(単数)ではなく
    #     .embeddings(複数の ContentEmbedding, 各 .values)を持つ。単一テキストでも
    #     list で返るため先頭要素の values を取り出す。これが無いと Gemini 埋め込みが
    #     常に None になり request_to_gemini_embed が RuntimeError を投げる。
    emb_list = getattr(response, "embeddings", None)
    if isinstance(emb_list, list) and emb_list:
        first = emb_list[0]
        vals = getattr(first, "values", None)
        if isinstance(vals, list):
            return vals

    # 2) dict 系
    if isinstance(response, dict):
        emb = response.get("embedding")
        # {"embedding": {"values": [...]}}
        if isinstance(emb, dict) and isinstance(emb.get("values"), list):
            return emb["values"]
        # ★ 追加: {"embedding": [...]}
        if isinstance(emb, list):
            return emb

        # {"embeddings": [{"values": [...]}, ...]}
        if isinstance(response.get("embeddings"), list):
            first = response["embeddings"][0] if response["embeddings"] else None
            if isinstance(first, dict) and isinstance(first.get("values"), list):
                return first["values"]

        # OpenAI 互換: {"data": [{"embedding": [...]}]}
        if isinstance(response.get("data"), list):
            item = response["data"][0] if response["data"] else None
            if isinstance(item, dict) and isinstance(item.get("embedding"), list):
                return item["embedding"]

        # Vertex: {"predictions": [{"embeddings": {"values": [...]}}]} など
        if isinstance(response.get("predictions"), list):
            pred = response["predictions"][0] if response["predictions"] else None
            if isinstance(pred, dict):
                for key in ("embedding", "embeddings"):
                    v = pred.get(key)
                    if isinstance(v, dict) and isinstance(v.get("values"), list):
                        return v["values"]

    return None


def request_to_gemini_embed(args, model, user_api_key: str | None = None):
    if genai is None:
        raise RuntimeError("google-genai is required for Gemini provider")

    api_key = user_api_key or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set")

    client = genai.Client(api_key=api_key)

    if isinstance(args, str):
        args = [args]

    embeds: list[list[float]] = []
    # 1 テキスト 1 リクエストだと件数ぶんリクエストが増えて rate limit に当たりやすいため、
    # API の上限件数ごとにまとめて送る
    for start in range(0, len(args), GEMINI_EMBED_BATCH_SIZE):
        chunk = args[start : start + GEMINI_EMBED_BATCH_SIZE]
        response = _gemini_embed_with_retry(client, model, chunk)
        values_list = _extract_gemini_embedding_values_list(response)
        if values_list is None or len(values_list) != len(chunk):
            # ここでキー一覧などをログに残すと調査が楽
            keys = list(response.keys()) if isinstance(response, dict) else type(response).__name__
            count = None if values_list is None else len(values_list)
            raise RuntimeError(
                f"Gemini embedding response did not contain {len(chunk)} 'values' lists "
                f"(got {count}) for text: {chunk[0][:50]}... (shape={keys})"
            )
        embeds.extend(values_list)

    return embeds


# batchEmbedContents が 1 リクエストで受け付ける件数の上限
GEMINI_EMBED_BATCH_SIZE = 100


def _extract_gemini_embedding_values_list(response: Any) -> list[list[float]] | None:
    """複数テキストを埋め込んだレスポンスから、入力順の values のリストを取り出す。"""
    emb_list = response.get("embeddings") if isinstance(response, dict) else getattr(response, "embeddings", None)
    if isinstance(emb_list, list):
        values_list = [e.get("values") if isinstance(e, dict) else getattr(e, "values", None) for e in emb_list]
        if all(isinstance(values, list) for values in values_list):
            return values_list
        return None
    values = extract_embedding_values(response)
    return [values] if isinstance(values, list) else None


def _gemini_embed_with_retry(client, model: str, contents: list[str]):
    """429 (rate limit) を chat 経路と同様に指数バックオフで再試行する。"""
    max_retries = 5
    base_wait = 8

    for attempt in range(max_retries):
        try:
            return client.models.embed_content(model=model, contents=contents)
        except Exception as e:
            if getattr(e, "code", None) != 429:
                raise

        if attempt >= max_retries - 1:
            logging.error(f"Gemini embedding API rate limit exceeded repeatedly after {max_retries} attempts.")
            raise GeminiRateLimitError("Gemini embedding API rate limit exceeded after retries")
        # ジッターを含む指数バックオフ: base * 2^attempt * (0.5 ~ 1.5)
        jitter = 0.5 + random.random()
        wait_time = min(int(base_wait * (2**attempt) * jitter), 60)
        logging.info(
            f"Gemini embedding rate limit hit, retrying after {wait_time} seconds (attempt {attempt + 1}/{max_retries})"
        )
        time.sleep(wait_time)

    raise RuntimeError("Gemini embedding API call failed after retries")


def request_to_azure_embed(args, model, user_api_key: str | None = None):
    azure_endpoint = os.getenv("AZURE_EMBEDDING_ENDPOINT")
    api_key = user_api_key or os.getenv("AZURE_EMBEDDING_API_KEY")
    api_version = os.getenv("AZURE_EMBEDDING_VERSION")
    deployment = os.getenv("AZURE_EMBEDDING_DEPLOYMENT_NAME")

    missing_vars = []
    if not azure_endpoint:
        missing_vars.append("AZURE_EMBEDDING_ENDPOINT")
    if not api_key:
        missing_vars.append("AZURE_EMBEDDING_API_KEY")
    if not api_version:
        missing_vars.append("AZURE_EMBEDDING_VERSION")
    if not deployment:
        missing_vars.append("AZURE_EMBEDDING_DEPLOYMENT_NAME")

    if missing_vars:
        raise RuntimeError(
            f"Azure OpenAI embedding environment variables not set: {', '.join(missing_vars)}. "
            f"Note: Use AZURE_EMBEDDING_* variables, not AZURE_OPENAI_*. "
            f"See .env.example for correct variable names."
        )

    client = AzureOpenAI(
        api_version=api_version,
        azure_endpoint=azure_endpoint,
        api_key=api_key,
    )

    try:
        response = client.embeddings.create(input=args, model=deployment)
    except (openai.NotFoundError, openai.APIConnectionError, openai.BadRequestError) as e:
        log_azure_config_hint(e, EMBEDDING_ENV_PREFIX)
        raise
    return [item.embedding for item in response.data]


__local_emb_model = None
__local_emb_model_loading_lock = threading.Lock()


def request_to_local_embed(args):
    global __local_emb_model
    # memo: モデルを遅延ロード＆キャッシュするために、グローバル変数を使用

    with __local_emb_model_loading_lock:
        # memo: スレッドセーフにするためにロックを使用
        if __local_emb_model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ModuleNotFoundError as exc:  # pragma: no cover - depends on install profile
                raise RuntimeError(
                    "Local embedding requires the optional 'embeddings' dependencies. "
                    "Install with: pip install 'kouchou-ai-analysis-core[embeddings]'"
                ) from exc

            model_name = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"
            __local_emb_model = SentenceTransformer(model_name)

    result = __local_emb_model.encode(args)
    return result.tolist()


def _test():
    # messages = [
    #     {"role": "system", "content": "英訳せよ"},
    #     {"role": "user", "content": "これはテストです"},
    # ]
    # response = request_to_chat_openai(messages=messages, model="gpt-4o", is_json=False)
    # print(response)
    # print(request_to_embed("Hello", "text-embedding-3-large"))
    print(request_to_azure_embed("Hello", "text-embedding-3-large"))


def _local_emb_test():
    data = [
        # 料理関連のグループ
        "トマトソースのパスタを作るのが好きです",
        "私はイタリアンの料理が得意です",
        "スパゲッティカルボナーラは簡単においしく作れます",
        # 天気関連のグループ
        "今日は晴れて気持ちがいい天気です",
        "明日の天気予報では雨が降るようです",
        "週末は天気が良くなりそうで外出するのに最適です",
        # 技術関連のグループ
        "新しいスマートフォンは処理速度が速くなりました",
        "最新のノートパソコンはバッテリー持ちが良いです",
        "ワイヤレスイヤホンの音質が向上しています",
        # ランダムなトピック（相関が低いはず）
        "猫は可愛い動物です",
        "チャーハンは簡単に作れる料理です",
        "図書館で本を借りてきました",
    ]
    emb = request_to_local_embed(data)
    print(emb)

    # コサイン類似度行列の出力
    from sklearn.metrics.pairwise import cosine_similarity

    cos_sim = cosine_similarity(emb)
    print(cos_sim)


def _jsonschema_test():
    # JSON schema request example
    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": "TranslationResponseModel",
            "schema": {
                "type": "object",
                "properties": {
                    "translation": {"type": "string", "description": "英訳結果"},
                    "politeness": {"type": "string", "description": "丁寧さのレベル（例: casual, polite, honorific）"},
                },
                "required": ["translation", "politeness"],
            },
        },
    }

    messages = [
        {
            "role": "system",
            "content": "あなたは翻訳者です。日本語を英語に翻訳してください。翻訳と丁寧さのレベルをJSON形式で返してください。",
        },
        {"role": "user", "content": "これは素晴らしい日です。"},
    ]

    response = request_to_chat_ai(messages=messages, model=DEFAULT_CHAT_MODEL, json_schema=response_format)
    print("JSON Schema response example:")
    print(response)


def _basemodel_test():
    # pydanticのBaseModelを使ってOpenAI APIにスキーマを指定してリクエストするテスト
    from pydantic import BaseModel, Field

    class CalendarEvent(BaseModel):
        name: str = Field(..., description="イベント名")
        date: str = Field(..., description="日付")
        participants: list[str] = Field(..., description="参加者")

    messages = [
        {"role": "system", "content": "Extract the event information."},
        {"role": "user", "content": "Alice and Bob are going to a science fair on Friday."},
    ]

    response = request_to_chat_ai(messages=messages, model=DEFAULT_CHAT_MODEL, json_schema=CalendarEvent)

    print("Pydantic(BaseModel) schema response example:")
    print(response)


def _local_llm_test():
    # ローカルLLMにリクエストを送信するテスト
    messages = [
        {"role": "system", "content": "Translate the following text to English."},
        {"role": "user", "content": "これはテストです"},
    ]
    response = request_to_local_llm(messages=messages, model="llama-3-elyza-jp-8b", address="localhost:1234")
    print("Local LLM response example:")
    print(response)


# OpenRouter の無料モデルは末尾が `:free`（例: `deepseek/deepseek-chat-v3-0324:free`）。
# これらは structured outputs (response_format=json_schema / beta parse) 非対応が多いため、
# 構造化出力を要求すると BadRequestError で落ちる。
_OPENROUTER_FREE_MODEL_SUFFIX = ":free"


def _is_openrouter_free_model(model: str | None) -> bool:
    return _normalize_model_name(model).endswith(_OPENROUTER_FREE_MODEL_SUFFIX)


def _should_use_openrouter_json_fallback(model: str | None) -> bool:
    """構造化出力(beta parse / json_schema)を避けて JSON モードへ最初から寄せるか。

    OpenRouter の無料モデルは structured outputs 非対応が多いため、既定で fallback する。
    `OPENROUTER_FORCE_JSON_FALLBACK` で明示的に上書きできる（1/true で常に fallback、
    0/false で無効化し通常の structured outputs を試す）。
    """
    override = os.getenv("OPENROUTER_FORCE_JSON_FALLBACK")
    if override is not None:
        normalized = override.strip().lower()
        if normalized in {"1", "true", "on", "enabled"}:
            return True
        if normalized in {"0", "false", "off", "disabled"}:
            return False
    return _is_openrouter_free_model(model)


def _extract_token_usage(response: Any) -> tuple[int, int, int]:
    if hasattr(response, "usage") and response.usage:
        return (
            response.usage.prompt_tokens or 0,
            response.usage.completion_tokens or 0,
            response.usage.total_tokens or 0,
        )
    return (0, 0, 0)


def _unwrap_openai_json_schema(schema: dict | None) -> dict | None:
    """OpenAI の response_format ラッパーから素の JSON スキーマ本体を取り出す。

    - `{"type": "json_object"}` → スキーマ無し（None）
    - `{"type": "json_schema", "json_schema": {"schema": {...}}}` → 中の素スキーマ
    - それ以外の dict → そのまま
    """
    if not isinstance(schema, dict):
        return None
    if schema.get("type") == "json_object":
        return None
    if schema.get("type") == "json_schema" and isinstance(schema.get("json_schema"), dict):
        inner = schema["json_schema"]
        if isinstance(inner.get("schema"), dict):
            return inner["schema"]
        return inner
    return schema


def _extract_json_text(content: str | None) -> str | None:
    """モデル出力から JSON 本体を取り出す。

    structured outputs 非対応モデルは markdown コードフェンスや前後の散文を付けて
    JSON を返すことがあるため、呼び出し側が `json.loads` できる形へ寄せる。
    どうしても JSON を取り出せなければ元の文字列を返し、呼び出し側のパースに委ねる。
    """
    if not content:
        return content

    candidate = content.strip()
    # ```json ... ``` のようなコードフェンスを剥がす
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z0-9_-]*\n?", "", candidate)
        if candidate.endswith("```"):
            candidate = candidate[:-3]
        candidate = candidate.strip()

    try:
        json.loads(candidate)
        return candidate
    except Exception:
        pass

    # 最初の括弧から最後の対応括弧までを JSON として抽出し直す
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = candidate.find(open_ch)
        end = candidate.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            snippet = candidate[start : end + 1]
            try:
                json.loads(snippet)
                return snippet
            except Exception:
                continue
    return candidate


class _OpenRouterStructuredOutputIgnored(Exception):
    """parse が HTTP 200 の応答を受け取った後、内容がスキーマに合わず検証で失敗した

    応答は受け取り済み（課金済み）なので、そのトークン数を usage に持たせて呼び出し側で合算する。
    """

    def __init__(self, usage: tuple[int, int, int], cause: Exception):
        super().__init__(f"structured output did not match the schema: {cause}")
        self.usage = usage


def _extract_raw_token_usage(raw_response: Any) -> tuple[int, int, int]:
    """生の HTTP 応答の JSON から usage を読む。読めなければ 0 とする"""
    try:
        usage = raw_response.http_response.json().get("usage") or {}
        return (
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            int(usage.get("total_tokens") or 0),
        )
    except Exception:
        return (0, 0, 0)


def _openrouter_structured_parse(
    client: OpenAI,
    model: str,
    messages: list[dict],
    json_schema: type[BaseModel],
    timeout_seconds: int,
) -> tuple[str, int, int, int]:
    """structured outputs 対応モデル向け: beta.chat.completions.parse を使う既存経路。

    response_format を無視したモデルの応答は、SDK の parse が受け取った後の検証で ValidationError になる。
    その場合も 1 回目の課金済みトークンを失わないよう、生の応答を受け取ってから parse し、
    検証に失敗したら usage を持たせた _OpenRouterStructuredOutputIgnored を投げる。
    """
    raw_response = client.beta.chat.completions.with_raw_response.parse(
        model=model,
        messages=messages,
        temperature=0,
        n=1,
        seed=0,
        response_format=json_schema,
        timeout=timeout_seconds,
    )
    try:
        response = raw_response.parse()
    except ValidationError as e:
        raise _OpenRouterStructuredOutputIgnored(_extract_raw_token_usage(raw_response), e) from e
    token_usage_input, token_usage_output, token_usage_total = _extract_token_usage(response)
    _raise_if_openai_response_blocked(response, "OpenRouter")
    return response.choices[0].message.content, token_usage_input, token_usage_output, token_usage_total


def _openrouter_json_fallback(
    client: OpenAI,
    model: str,
    messages: list[dict],
    json_schema: dict | type[BaseModel] | None,
    timeout_seconds: int,
    api_key: str | None = None,
) -> tuple[str, int, int, int]:
    """structured outputs 非対応モデル向けのフォールバック経路。

    `api_key` はログの伏せ字に使う（環境変数に無い、引数で渡されたキーも完全一致で伏せる）。

    ローカル LLM 経路と同様に `chat.completions.create` を使い、
    まず `response_format={"type": "json_object"}` を試す。これも非対応なら
    response_format 無し（プロンプトのみで JSON 強制）へ段階的に落とす。
    スキーマが分かる場合はプロンプトへスキーマを注入し、出力から JSON 本体を抽出して返す。
    """
    schema_dict: dict | None = None
    if isinstance(json_schema, type) and issubclass(json_schema, BaseModel):
        schema_dict = json_schema.model_json_schema()
    elif isinstance(json_schema, dict):
        schema_dict = _unwrap_openai_json_schema(json_schema)

    fallback_messages = list(messages)
    if schema_dict is not None:
        instruction = (
            "You must respond with a single valid JSON value that conforms to the following "
            "JSON Schema. Output only raw JSON. Do not wrap it in markdown code fences and do "
            "not add any explanation.\n\nJSON Schema:\n" + json.dumps(schema_dict, ensure_ascii=False)
        )
        fallback_messages = fallback_messages + [{"role": "system", "content": instruction}]

    base_payload: dict[str, Any] = {
        "model": model,
        "messages": fallback_messages,
        "temperature": 0,
        "n": 1,
        "seed": 0,
        "timeout": timeout_seconds,
    }

    # JSON モード → response_format 無し(プロンプト強制)の順に段階的フォールバック
    attempts: list[dict[str, Any]] = [
        {**base_payload, "response_format": {"type": "json_object"}},
        base_payload,
    ]

    last_error: openai.BadRequestError | None = None
    for payload in attempts:
        try:
            response = client.chat.completions.create(**payload)
            token_usage_input, token_usage_output, token_usage_total = _extract_token_usage(response)
            _raise_if_openai_response_blocked(response, "OpenRouter")
            content = _extract_json_text(response.choices[0].message.content)
            return content, token_usage_input, token_usage_output, token_usage_total
        except openai.BadRequestError as e:
            last_error = e
            logging.warning(
                "OpenRouter JSON fallback attempt failed "
                f"(model={model}, response_format={payload.get('response_format')}): {redact_secrets(str(e), (api_key,))}"
            )
            continue
    # すべての fallback 試行が BadRequestError で失敗
    assert last_error is not None
    raise last_error


# 429 の送り直しは request_to_chat_ai（services/rate_limit.py）だけが行う
def request_to_openrouter_chatcompletion(
    messages: list[dict],
    model: str,
    is_json: bool = False,
    json_schema: dict | type[BaseModel] = None,
    user_api_key: str | None = None,
    timeout_seconds: int = DEFAULT_REQUEST_TIMEOUT_SECONDS,
) -> tuple[str, int, int, int]:  # 戻り値を文字列とトークン使用量(入力・出力・合計)のタプルに変更
    api_key = user_api_key or os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY environment variable is not set")

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        http_client=chat_http_client(),
    )

    use_pydantic = isinstance(json_schema, type) and issubclass(json_schema, BaseModel)
    # dict で structured outputs(json_schema)を要求しているか（json_object 単体は含めない）
    structured_dict_schema = isinstance(json_schema, dict) and json_schema.get("type") == "json_schema"
    prefer_json_fallback = _should_use_openrouter_json_fallback(model)

    try:
        if use_pydantic:
            # 取り直す前の課金済みリクエストのトークン数（入力・出力・合計）
            spent_usage = (0, 0, 0)
            if not prefer_json_fallback:
                try:
                    return _openrouter_structured_parse(client, model, messages, json_schema, timeout_seconds)
                except (openai.BadRequestError, ValidationError, _OpenRouterStructuredOutputIgnored) as e:
                    # structured outputs 非対応モデルは 400 で落ちるため JSON モードへ切り替える。
                    # 400 にならず response_format を無視するモデルもあり、コードフェンス付きの JSON を
                    # 返すと SDK の parse が検証で失敗する。これも JSON モードで取り直す。
                    # 後者は 1 回目も課金済みなので、そのトークン数を取り直しの分に足して返す
                    if isinstance(e, _OpenRouterStructuredOutputIgnored):
                        spent_usage = e.usage
                    logging.warning(
                        f"OpenRouter structured outputs unsupported (model={model}); falling back to JSON mode: {redact_secrets(str(e), (api_key,))}"
                    )
            content, *fallback_usage = _openrouter_json_fallback(
                client, model, messages, json_schema, timeout_seconds, api_key
            )
            token_usage_input, token_usage_output, token_usage_total = (
                spent + added for spent, added in zip(spent_usage, fallback_usage, strict=True)
            )
            return content, token_usage_input, token_usage_output, token_usage_total

        if structured_dict_schema and prefer_json_fallback:
            return _openrouter_json_fallback(client, model, messages, json_schema, timeout_seconds, api_key)

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "n": 1,
            "seed": 0,
            "timeout": timeout_seconds,
        }

        if is_json:
            payload["response_format"] = {"type": "json_object"}
        if json_schema:  # 両方有効化されていたら、json_schemaを優先
            payload["response_format"] = json_schema

        try:
            response = client.chat.completions.create(**payload)
        except openai.BadRequestError as e:
            if not structured_dict_schema:
                raise
            # dict スキーマでも structured outputs 非対応なら JSON モードへ fallback
            logging.warning(
                f"OpenRouter structured outputs unsupported (model={model}); falling back to JSON mode: {redact_secrets(str(e), (api_key,))}"
            )
            return _openrouter_json_fallback(client, model, messages, json_schema, timeout_seconds, api_key)

        token_usage_input, token_usage_output, token_usage_total = _extract_token_usage(response)
        _raise_if_openai_response_blocked(response, "OpenRouter")
        return response.choices[0].message.content, token_usage_input, token_usage_output, token_usage_total
    except openai.RateLimitError as e:
        logging.warning(f"OpenRouter API rate limit hit: {redact_secrets(str(e), (api_key,))}")
        raise
    except openai.AuthenticationError as e:
        logging.error(f"OpenRouter API authentication error: {redact_secrets(str(e), (api_key,))}")
        raise
    except openai.BadRequestError as e:
        logging.error(f"OpenRouter API bad request error: {redact_secrets(str(e), (api_key,))}")
        raise


if __name__ == "__main__":
    # _test()
    # _test()
    # _jsonschema_test()
    # _basemodel_test()
    # _local_emb_test()
    # _local_llm_test()
    pass
