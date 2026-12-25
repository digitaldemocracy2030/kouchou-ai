import os
import types
from unittest.mock import MagicMock, patch

import openai
import pytest
from analysis_core.services import rate_limit
from analysis_core.services.llm import (
    _openai_flex_timeout_seconds,
    _should_use_openai_flex,
    _validate_model,
    extract_embedding_values,
    request_to_azure_chatcompletion,
    request_to_azure_embed,  # noqa: F401
    request_to_chat_ai,
    request_to_embed,  # noqa: F401
    request_to_openai,
)
from analysis_core.services.timeouts import DEFAULT_REQUEST_TIMEOUT_SECONDS
from openai import AzureOpenAI  # noqa: F401
from pydantic import BaseModel, Field

# request_to_chat_ai が既定で渡す timeout は、import 時に .env / 環境変数
# LLM_REQUEST_TIMEOUT_SECONDS から決まる。開発者の .env に左右されないよう、
# 期待値は固定の 300 ではなく DEFAULT_REQUEST_TIMEOUT_SECONDS から取る。


@pytest.fixture(autouse=True)
def fast_rate_limit(monkeypatch):
    """429 の送り直し（request_to_chat_ai が行う）を試験では待たない。"""
    monkeypatch.setattr(rate_limit.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(rate_limit, "RATE_LIMIT_PAUSE_SECONDS", 0)
    rate_limit.reset_rate_limiter()
    yield
    rate_limit.reset_rate_limiter()


class TestLLMService:
    """LLMサービスのテスト"""

    @pytest.fixture
    def mock_openai_response(self):
        """OpenAIのレスポンスをモック化するフィクスチャ"""
        mock_choice = MagicMock()
        mock_choice.message.content = "This is a test response"

        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        return mock_response

    @pytest.fixture
    def mock_openai_embedding_response(self):
        """OpenAIの埋め込みレスポンスをモック化するフィクスチャ"""
        mock_item = MagicMock()
        mock_item.embedding = [0.1, 0.2, 0.3]

        mock_response = MagicMock()
        mock_response.data = [mock_item]
        return mock_response

    @pytest.fixture
    def mock_openai_parse_response(self):
        """OpenAIのパースレスポンスをモック化するフィクスチャ"""
        mock_choice = MagicMock()
        mock_choice.message.content = {"test": "This is a test response"}

        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        return mock_response

    def test_request_to_openai_success(self, mock_openai_response):
        """request_to_openai: 成功時はレスポンスのコンテンツを返す"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, token_input, token_output, token_total = request_to_openai(messages, model="gpt-4")

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15

    def test_request_to_openai_with_json(self, mock_openai_response):
        """request_to_openai: JSON形式のレスポンスを要求できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, token_input, token_output, token_total = request_to_openai(messages, model="gpt-4", is_json=True)

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15

        # JSON形式のレスポンスを要求していることを確認
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_openai(messages, model="gpt-4", is_json=True)
            args, kwargs = mock_client.chat.completions.create.call_args
            assert kwargs["response_format"] == {"type": "json_object"}

    def test_request_to_openai_with_json_schema(self, mock_openai_response):
        """request_to_openai: JSON Schemaを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # JSON Schemaを定義
        json_schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "TestSchema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "test": {"type": "string"},
                    },
                    "required": ["test"],
                },
            },
        }

        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, token_input, token_output, token_total = request_to_openai(
                messages, model="gpt-4", json_schema=json_schema
            )

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15

        # JSON Schemaを指定していることを確認
        args, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["response_format"] == json_schema

    def test_request_to_openai_with_pydantic_model(self, mock_openai_parse_response):
        """request_to_openai: Pydantic BaseModelを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # テスト用のPydantic BaseModelを定義
        class TestModel(BaseModel):
            test: str = Field(..., description="テスト用フィールド")

        mock_openai_parse_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.beta.chat.completions.with_raw_response.parse.return_value.parse.return_value = (
            mock_openai_parse_response
        )

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, token_input, token_output, token_total = request_to_openai(
                messages, model="gpt-4", json_schema=TestModel
            )

        assert response == {"test": "This is a test response"}
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15

        # Pydantic BaseModelを指定していることを確認
        args, kwargs = mock_client.beta.chat.completions.with_raw_response.parse.call_args
        assert kwargs["response_format"] == TestModel

    @staticmethod
    def _make_mock_openai_client(mock_openai_response):
        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response
        mock_client.beta.chat.completions.with_raw_response.parse.return_value.parse.return_value = mock_openai_response
        return mock_client

    @pytest.fixture
    def flex_env(self):
        """Flex関連の環境変数を開発環境の設定から切り離す"""
        env = {k: v for k, v in os.environ.items() if k not in {"OPENAI_USE_FLEX", "OPENAI_FLEX_TIMEOUT_SECONDS"}}
        with patch.dict(os.environ, env, clear=True):
            yield

    @pytest.mark.parametrize(
        ("model", "expected"),
        [
            ("gpt-5.6-terra", True),
            ("gpt-5.6-luna", True),
            ("gpt-5-mini", True),
            ("GPT-6-Astra", True),
            ("o3", True),
            ("o4-mini", True),
            ("gpt-5-pro", False),
            ("gpt-5.5-pro", False),
            ("gpt-5-chat-latest", False),
            ("gpt-5-codex", False),
            ("gpt-4o-mini", False),
            ("o3-mini", False),
            ("", False),
            (None, False),
        ],
    )
    def test_should_use_openai_flex_by_model(self, flex_env, model, expected):
        """Flex対応モデルのみでFlex Processingを有効にする"""
        assert _should_use_openai_flex(model) is expected

    @pytest.mark.parametrize(
        ("override", "model", "expected"),
        [
            ("false", "gpt-5.6-terra", False),
            ("0", "gpt-5.6-terra", False),
            ("true", "gpt-4o-mini", True),
            ("ON", "gpt-4o-mini", True),
            ("unexpected", "gpt-5.6-terra", True),
            ("unexpected", "gpt-4o-mini", False),
        ],
    )
    def test_should_use_openai_flex_env_override(self, flex_env, override, model, expected):
        """OPENAI_USE_FLEXでFlex Processingの利用を明示的に上書きできる"""
        with patch.dict(os.environ, {"OPENAI_USE_FLEX": override}):
            assert _should_use_openai_flex(model) is expected

    def test_request_to_openai_uses_flex_for_supported_gpt_models(self, flex_env, mock_openai_response):
        """GPT-5/6系ではFlex Processingを利用し、タイムアウトをFlex向けに延ばす"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_openai(messages, model="gpt-5.6-terra", timeout_seconds=300)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["service_tier"] == "flex"
        assert kwargs["timeout"] == 900

    def test_request_to_openai_flex_timeout_respects_larger_request_timeout(self, flex_env, mock_openai_response):
        """通常のタイムアウトがFlex用より長い場合はそちらを使う"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with (
            patch("analysis_core.services.llm.OpenAI", return_value=mock_client),
            patch.dict(os.environ, {"OPENAI_FLEX_TIMEOUT_SECONDS": "600"}),
        ):
            request_to_openai(messages, model="gpt-5.6-terra", timeout_seconds=1200)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["timeout"] == 1200

    def test_request_to_openai_uses_flex_for_pydantic_schema(self, flex_env, mock_openai_response):
        """Pydanticスキーマ経由(beta.parse)でもFlex Processingを利用する"""

        class TestModel(BaseModel):
            name: str

        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_openai(messages, model="gpt-5.6-terra", json_schema=TestModel)

        _, kwargs = mock_client.beta.chat.completions.with_raw_response.parse.call_args
        assert kwargs["service_tier"] == "flex"
        assert kwargs["response_format"] == TestModel
        assert "temperature" not in kwargs
        mock_client.chat.completions.create.assert_not_called()

    def test_request_to_openai_skips_flex_for_legacy_models(self, flex_env, mock_openai_response):
        """GPT-4系はFlex Processingを使わず、タイムアウトも通常のまま"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_openai(messages, model="gpt-4o-mini", timeout_seconds=300)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert "service_tier" not in kwargs
        assert kwargs["timeout"] == 300
        assert kwargs["temperature"] == 0

    def test_request_to_openai_allow_flex_false_uses_standard_tier(self, flex_env, mock_openai_response):
        """allow_flex=False なら標準処理を明示し、タイムアウトを Flex 向けに延ばさない（接続確認用）"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_chat_ai(messages, model="gpt-5.6-luna", timeout_seconds=30, allow_flex=False)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["service_tier"] == "default"
        assert kwargs["timeout"] == 30

    def test_request_to_openai_env_override_disables_flex(self, flex_env, mock_openai_response):
        """OPENAI_USE_FLEX=falseならGPT-5系でも標準処理を使う"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with (
            patch("analysis_core.services.llm.OpenAI", return_value=mock_client),
            patch.dict(os.environ, {"OPENAI_USE_FLEX": "false"}),
        ):
            request_to_openai(messages, model="gpt-5.6-terra", timeout_seconds=300)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert "service_tier" not in kwargs
        assert kwargs["timeout"] == 300

    @pytest.mark.parametrize("model", ["gpt-5.6-terra", "gpt-5-mini", "o3-mini", "o4-mini"])
    def test_request_to_openai_omits_temperature_for_reasoning_models(self, flex_env, mock_openai_response, model):
        """GPT-5/6系とo系はtemperature=0を拒否するので送らない"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            request_to_openai(messages, model=model)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert "temperature" not in kwargs
        assert kwargs["seed"] == 0

    @pytest.mark.parametrize("code", ["flex_unavailable", "resource_unavailable"])
    def test_request_to_openai_flex_falls_back_to_standard_on_rate_limit(self, flex_env, mock_openai_response, code):
        """Flexがリソース不足の429を返したら標準処理(default)で再送する。
        公式ガイドのコード flex_unavailable と、以前の名前 resource_unavailable の両方"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)
        rate_limit_error = openai.RateLimitError(message="Flex unavailable", response=MagicMock(), body={"code": code})
        mock_client.chat.completions.create.side_effect = [rate_limit_error, mock_openai_response]

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, token_input, token_output, token_total = request_to_openai(
                messages, model="gpt-5.6-terra", timeout_seconds=300
            )

        assert response == "This is a test response"
        assert (token_input, token_output, token_total) == (10, 5, 15)
        assert mock_client.chat.completions.create.call_count == 2
        first_kwargs = mock_client.chat.completions.create.call_args_list[0].kwargs
        second_kwargs = mock_client.chat.completions.create.call_args_list[1].kwargs
        assert first_kwargs["service_tier"] == "flex"
        assert first_kwargs["timeout"] == 900
        assert second_kwargs["service_tier"] == "default"
        assert second_kwargs["timeout"] == 300

    def test_request_to_openai_flex_ordinary_rate_limit_retries_on_flex(self, flex_env, mock_openai_response):
        """Flex利用中でもリソース不足以外の429は標準処理へ切り替えず、Flexのまま送り直す(request_to_chat_ai が送り直す)"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded", response=MagicMock(), body={"code": "rate_limit_exceeded"}
        )
        mock_client.chat.completions.create.side_effect = [rate_limit_error, mock_openai_response]

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, *_ = request_to_chat_ai(messages, model="gpt-5.6-terra", provider="openai", timeout_seconds=300)

        assert response == "This is a test response"
        tiers = [c.kwargs["service_tier"] for c in mock_client.chat.completions.create.call_args_list]
        assert tiers == ["flex", "flex"]

    def test_request_to_chat_ai_flex_retry_after_standard_429_starts_from_flex(self, flex_env, mock_openai_response):
        """標準処理で429になったら、request_to_chat_ai の送り直しは Flex から試し直す
        (Flex のリソース不足は課金されず、空いていれば Flex で通る)"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)
        flex_unavailable = openai.RateLimitError(
            message="Flex unavailable", response=MagicMock(), body={"code": "flex_unavailable"}
        )
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded", response=MagicMock(), body={"code": "rate_limit_exceeded"}
        )
        mock_client.chat.completions.create.side_effect = [
            flex_unavailable,
            rate_limit_error,
            flex_unavailable,
            mock_openai_response,
        ]

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            response, *_ = request_to_chat_ai(messages, model="gpt-5.6-terra", provider="openai", timeout_seconds=300)

        assert response == "This is a test response"
        tiers = [c.kwargs["service_tier"] for c in mock_client.chat.completions.create.call_args_list]
        assert tiers == ["flex", "default", "flex", "default"]

    def test_request_to_openai_flex_fallback_reraises_standard_429(self, flex_env, mock_openai_response):
        """標準処理側の429は、request_to_openai では送り直さずに再送出する(送り直しは request_to_chat_ai が行う)"""
        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_mock_openai_client(mock_openai_response)
        flex_unavailable = openai.RateLimitError(
            message="Flex unavailable", response=MagicMock(), body={"code": "flex_unavailable"}
        )
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded", response=MagicMock(), body={"code": "rate_limit_exceeded"}
        )
        mock_client.chat.completions.create.side_effect = [flex_unavailable] + [rate_limit_error] * 3

        with (
            patch("analysis_core.services.llm.OpenAI", return_value=mock_client),
            pytest.raises(openai.RateLimitError),
        ):
            request_to_openai(messages, model="gpt-5.6-terra", timeout_seconds=300)

        assert mock_client.chat.completions.create.call_count == 2

    @pytest.mark.parametrize("raw", ["", "  "])
    def test_openai_flex_timeout_empty_env_uses_default(self, flex_env, raw):
        """OPENAI_FLEX_TIMEOUT_SECONDSが空なら既定値(900秒)を使う"""
        with patch.dict(os.environ, {"OPENAI_FLEX_TIMEOUT_SECONDS": raw}):
            assert _openai_flex_timeout_seconds(300) == 900

    def test_openai_flex_timeout_invalid_env_mentions_variable(self, flex_env):
        """OPENAI_FLEX_TIMEOUT_SECONDSが不正な場合は変数名を含むエラーにする"""
        with (
            patch.dict(os.environ, {"OPENAI_FLEX_TIMEOUT_SECONDS": "abc"}),
            pytest.raises(ValueError, match="OPENAI_FLEX_TIMEOUT_SECONDS"),
        ):
            _openai_flex_timeout_seconds(300)

    def test_request_to_openai_rate_limit_error_retry(self):
        """request_to_chat_ai(openai): レート制限エラーが発生した場合は待って送り直す"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # 最初の2回はRateLimitErrorを発生させ、3回目は正常なレスポンスを返す
        mock_response = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "This is a test response after retry"
        mock_response.choices = [mock_choice]
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )

        # side_effectに複数の値を指定すると、呼び出しごとに順番に返される
        side_effects = [rate_limit_error, rate_limit_error, mock_response]

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = side_effects

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            # 送り直した後に正常なレスポンスが返されることを確認
            response, token_input, token_output, token_total = request_to_chat_ai(
                messages, model="gpt-4", provider="openai"
            )
            assert response == "This is a test response after retry"
            assert token_input == 10
            assert token_output == 5
            assert token_total == 15
            assert mock_client.chat.completions.create.call_count == 3

    def test_request_to_openai_rate_limit_error_max_retries(self):
        """request_to_openai: レート制限エラーは送り直さずに再発生させる(送り直しは request_to_chat_ai が行う)"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # 4回連続でRateLimitErrorを発生させる
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )

        # OpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [rate_limit_error] * 4

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            with pytest.raises(openai.RateLimitError):
                request_to_openai(messages, model="gpt-4")
            assert mock_client.chat.completions.create.call_count == 1

    def test_request_to_openai_authentication_error(self):
        """request_to_openai: 認証エラーが発生した場合は例外を再発生させる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # OpenAIクライアントをモック化してAuthenticationErrorを発生させる
        auth_error = openai.AuthenticationError(
            message="Invalid API key",
            response=MagicMock(),
            body=MagicMock(),
        )

        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = auth_error

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            with pytest.raises(openai.AuthenticationError):
                request_to_openai(messages, model="gpt-4")

    def test_request_to_openai_bad_request_error(self):
        """request_to_openai: 不正なリクエストエラーが発生した場合は例外を再発生させる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # OpenAIクライアントをモック化してBadRequestErrorを発生させる
        bad_request_error = openai.BadRequestError(
            message="Bad request",
            response=MagicMock(),
            body=MagicMock(),
        )

        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = bad_request_error

        with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
            with pytest.raises(openai.BadRequestError):
                request_to_openai(messages, model="gpt-4")

    def test_request_to_azure_chatcompletion_success(self, mock_openai_response):
        """request_to_azure_chatcompletion: 成功時はレスポンスのコンテンツを返す"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                response, token_input, token_output, token_total = request_to_azure_chatcompletion(messages)

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15
        mock_client.chat.completions.create.assert_called_once()

    def test_request_to_azure_chatcompletion_with_json(self, mock_openai_response):
        """request_to_azure_chatcompletion: JSON形式のレスポンスを要求できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        mock_openai_response.usage.prompt_tokens = 10
        mock_openai_response.usage.completion_tokens = 5
        mock_openai_response.usage.total_tokens = 15

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                response, token_input, token_output, token_total = request_to_azure_chatcompletion(
                    messages, is_json=True
                )

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15
        # JSON形式のレスポンスを要求していることを確認
        mock_client.chat.completions.create.assert_called_once()
        args, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["response_format"] == {"type": "json_object"}

    def test_request_to_azure_chatcompletion_with_json_schema(self, mock_openai_response):
        """request_to_azure_chatcompletion: JSON Schemaを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response

        mock_openai_response.usage.prompt_tokens = 10
        mock_openai_response.usage.completion_tokens = 5
        mock_openai_response.usage.total_tokens = 15

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        # JSON Schemaを定義
        json_schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "TestSchema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "test": {"type": "string"},
                    },
                    "required": ["test"],
                },
            },
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                response, token_input, token_output, token_total = request_to_azure_chatcompletion(
                    messages, json_schema=json_schema
                )

        assert response == "This is a test response"
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15
        # JSON Schemaを指定していることを確認
        mock_client.chat.completions.create.assert_called_once()
        args, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["response_format"] == json_schema

    def test_request_to_azure_chatcompletion_with_pydantic_model(self):
        """request_to_azure_chatcompletion: Pydantic BaseModelを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # テスト用のPydantic BaseModelを定義
        class TestModel(BaseModel):
            test: str = Field(..., description="テスト用フィールド")

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        # beta.chat.completions.with_raw_response.parse の戻り値をモック化
        mock_parse_response = MagicMock()
        mock_choice = MagicMock()
        mock_message = MagicMock()
        mock_parsed = MagicMock()
        mock_parsed.model_dump.return_value = {"test": "This is a test response"}
        mock_message.parsed = mock_parsed
        mock_choice.message = mock_message
        mock_parse_response.choices = [mock_choice]
        mock_client.beta.chat.completions.with_raw_response.parse.return_value.parse.return_value = mock_parse_response

        mock_parse_response.usage.prompt_tokens = 10
        mock_parse_response.usage.completion_tokens = 5
        mock_parse_response.usage.total_tokens = 15

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                response, token_input, token_output, token_total = request_to_azure_chatcompletion(
                    messages, json_schema=TestModel
                )

        assert response == {"test": "This is a test response"}
        assert token_input == 10
        assert token_output == 5
        assert token_total == 15
        # Pydantic BaseModelを指定していることを確認
        mock_client.beta.chat.completions.with_raw_response.parse.assert_called_once()
        args, kwargs = mock_client.beta.chat.completions.with_raw_response.parse.call_args
        assert kwargs["response_format"] == TestModel

    def test_request_to_azure_chatcompletion_rate_limit_error(self):
        """request_to_azure_chatcompletion: レート制限エラーが発生した場合は例外を再発生させる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # AzureOpenAIクライアントをモック化してRateLimitErrorを発生させる
        mock_client = MagicMock()
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )
        mock_client.chat.completions.create.side_effect = rate_limit_error

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                with pytest.raises(openai.RateLimitError):
                    request_to_azure_chatcompletion(messages)
                assert mock_client.chat.completions.create.call_count == 1

    def test_request_to_azure_chatcompletion_rate_limit_error_retry(self):
        """request_to_chat_ai(azure): レート制限エラーが発生した場合は待って送り直す"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # 最初の2回はRateLimitErrorを発生させ、3回目は正常なレスポンスを返す
        mock_response = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "This is a test response after retry"
        mock_response.choices = [mock_choice]
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        # usageプロパティを設定
        mock_response.usage = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.usage.total_tokens = 15

        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        # side_effectに複数の値を指定すると、呼び出しごとに順番に返される
        mock_client.chat.completions.create.side_effect = [rate_limit_error, rate_limit_error, mock_response]

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                # 送り直した後に正常なレスポンスが返されることを確認
                response, token_input, token_output, token_total = request_to_chat_ai(messages, provider="azure")
                assert response == "This is a test response after retry"
                assert token_input == 10
                assert token_output == 5
                assert token_total == 15
                assert mock_client.chat.completions.create.call_count == 3

    def test_request_to_azure_chatcompletion_rate_limit_error_max_retries(self):
        """request_to_azure_chatcompletion: レート制限エラーは送り直さずに再発生させる(送り直しは request_to_chat_ai が行う)"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # 4回連続でRateLimitErrorを発生させる
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )

        # AzureOpenAIクライアントをモック化
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [rate_limit_error] * 4

        # 環境変数をモック化
        env_vars = {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": "test-deployment",
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                with pytest.raises(openai.RateLimitError):
                    request_to_azure_chatcompletion(messages)
                assert mock_client.chat.completions.create.call_count == 1

    @staticmethod
    def _azure_env(deployment):
        return {
            "AZURE_CHATCOMPLETION_ENDPOINT": "https://example.azure.com",
            "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME": deployment,
            "AZURE_CHATCOMPLETION_API_KEY": "test-api-key",
            "AZURE_CHATCOMPLETION_VERSION": "2023-05-15",
            # 推論モデル判定は実モデル名・明示指定を優先するので、開発者の .env の値を消してデプロイ名で判定させる
            "AZURE_CHATCOMPLETION_MODEL_NAME": "",
            "AZURE_CHATCOMPLETION_REASONING": "",
        }

    @staticmethod
    def _make_azure_parse_client():
        """beta.chat.completions.with_raw_response.parse の戻り値をモック化したAzureクライアントを返す"""
        mock_client = MagicMock()
        mock_parse_response = MagicMock()
        mock_choice = MagicMock()
        mock_message = MagicMock()
        mock_parsed = MagicMock()
        mock_parsed.model_dump.return_value = {"test": "This is a test response"}
        mock_message.parsed = mock_parsed
        mock_choice.message = mock_message
        mock_parse_response.choices = [mock_choice]
        mock_parse_response.usage.prompt_tokens = 10
        mock_parse_response.usage.completion_tokens = 5
        mock_parse_response.usage.total_tokens = 15
        mock_client.beta.chat.completions.with_raw_response.parse.return_value.parse.return_value = mock_parse_response
        return mock_client

    @pytest.mark.parametrize("deployment", ["o3", "gpt-5", "o4-mini", "GPT-6-Astra"])
    def test_request_to_azure_chatcompletion_omits_temperature_for_reasoning_deployment(
        self, mock_openai_response, deployment
    ):
        """推論モデルのAzureデプロイ(o3/gpt-5等)ではtemperatureを送らない(400回避)。create経路。"""
        messages = [{"role": "user", "content": "Hello, world!"}]

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response
        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        with patch.dict(os.environ, self._azure_env(deployment)):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                request_to_azure_chatcompletion(messages)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert "temperature" not in kwargs
        # temperature以外のパラメータはそのまま維持する
        assert kwargs["seed"] == 0
        assert kwargs["n"] == 1

    def test_request_to_azure_chatcompletion_sets_temperature_for_normal_deployment(self, mock_openai_response):
        """通常のAzureデプロイ(gpt-4o)ではtemperature=0を送る。create経路。"""
        messages = [{"role": "user", "content": "Hello, world!"}]

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_openai_response
        mock_openai_response.configure_mock(
            **{"usage.prompt_tokens": 10, "usage.completion_tokens": 5, "usage.total_tokens": 15}
        )

        with patch.dict(os.environ, self._azure_env("gpt-4o")):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                request_to_azure_chatcompletion(messages)

        _, kwargs = mock_client.chat.completions.create.call_args
        assert kwargs["temperature"] == 0

    @pytest.mark.parametrize("deployment", ["o3", "gpt-5"])
    def test_request_to_azure_chatcompletion_omits_temperature_for_reasoning_deployment_parse(self, deployment):
        """推論モデルのAzureデプロイではparse経路でもtemperatureを送らない。"""

        class TestModel(BaseModel):
            test: str = Field(..., description="テスト用フィールド")

        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_azure_parse_client()

        with patch.dict(os.environ, self._azure_env(deployment)):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                request_to_azure_chatcompletion(messages, json_schema=TestModel)

        mock_client.beta.chat.completions.with_raw_response.parse.assert_called_once()
        _, kwargs = mock_client.beta.chat.completions.with_raw_response.parse.call_args
        assert "temperature" not in kwargs
        # temperature以外のパラメータはそのまま維持する
        assert kwargs["response_format"] == TestModel
        assert kwargs["seed"] == 0
        assert kwargs["n"] == 1

    def test_request_to_azure_chatcompletion_sets_temperature_for_normal_deployment_parse(self):
        """通常のAzureデプロイ(gpt-4o)ではparse経路でもtemperature=0を送る。"""

        class TestModel(BaseModel):
            test: str = Field(..., description="テスト用フィールド")

        messages = [{"role": "user", "content": "Hello, world!"}]
        mock_client = self._make_azure_parse_client()

        with patch.dict(os.environ, self._azure_env("gpt-4o")):
            with patch("analysis_core.services.llm.AzureOpenAI", return_value=mock_client):
                request_to_azure_chatcompletion(messages, json_schema=TestModel)

        _, kwargs = mock_client.beta.chat.completions.with_raw_response.parse.call_args
        assert kwargs["temperature"] == 0

    def test_request_to_chat_openai_use_openai(self, mock_openai_response):
        """request_to_chat_openai: provider=openaiの場合はrequest_to_openaiを使用する"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # request_to_openaiをモック化
        with patch(
            "analysis_core.services.llm.request_to_openai", return_value=("OpenAI response", 50, 50, 100)
        ) as mock_request_to_openai:
            response, token_input, token_output, token_total = request_to_chat_ai(
                messages, model="gpt-4o", provider="openai"
            )

        assert response == "OpenAI response"
        assert token_input == 50
        assert token_output == 50
        assert token_total == 100
        mock_request_to_openai.assert_called_once_with(
            messages, "gpt-4o", False, None, None, DEFAULT_REQUEST_TIMEOUT_SECONDS, True
        )

    def test_request_to_chat_openai_use_azure(self, mock_openai_response):
        """request_to_chat_openai: provider=azureの場合はrequest_to_azure_chatcompletionを使用する"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # request_to_azure_chatcompletionをモック化
        with patch(
            "analysis_core.services.llm.request_to_azure_chatcompletion",
            return_value=("Azure response", 75, 75, 150),
        ) as mock_request_to_azure:
            response, token_input, token_output, token_total = request_to_chat_ai(
                messages, model="gpt-4o", is_json=True, provider="azure"
            )

        assert response == "Azure response"
        assert token_input == 75
        assert token_output == 75
        assert token_total == 150
        mock_request_to_azure.assert_called_once_with(messages, True, None, None, DEFAULT_REQUEST_TIMEOUT_SECONDS)

    def test_request_to_chat_openai_with_json_schema(self, mock_openai_response):
        """request_to_chat_openai: json_schemaパラメータを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # JSON Schemaを定義
        json_schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "TestSchema",
                "schema": {
                    "type": "object",
                    "properties": {
                        "test": {"type": "string"},
                    },
                    "required": ["test"],
                },
            },
        }

        # request_to_openaiをモック化
        with patch(
            "analysis_core.services.llm.request_to_openai", return_value=("OpenAI response", 100, 100, 200)
        ) as mock_request_to_openai:
            response, token_input, token_output, token_total = request_to_chat_ai(
                messages, model="gpt-4o", json_schema=json_schema, provider="openai"
            )

        assert response == "OpenAI response"
        assert token_input == 100
        assert token_output == 100
        assert token_total == 200
        mock_request_to_openai.assert_called_once_with(
            messages, "gpt-4o", False, json_schema, None, DEFAULT_REQUEST_TIMEOUT_SECONDS, True
        )

    def test_request_to_chat_openai_with_pydantic_model(self, mock_openai_response):
        """request_to_chat_openai: Pydantic BaseModelを指定できる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello, world!"},
        ]

        # テスト用のPydantic BaseModelを定義
        class TestModel(BaseModel):
            test: str = Field(..., description="テスト用フィールド")

        # request_to_openaiをモック化
        with patch(
            "analysis_core.services.llm.request_to_openai", return_value=("OpenAI response", 125, 125, 250)
        ) as mock_request_to_openai:
            response, token_input, token_output, token_total = request_to_chat_ai(
                messages, model="gpt-4o", json_schema=TestModel, provider="openai"
            )

        assert response == "OpenAI response"
        assert token_input == 125
        assert token_output == 125
        assert token_total == 250
        mock_request_to_openai.assert_called_once_with(
            messages, "gpt-4o", False, TestModel, None, DEFAULT_REQUEST_TIMEOUT_SECONDS, True
        )

    def test_validate_model_valid(self):
        """_validate_model: 有効なモデルの場合は例外を発生させない"""
        # 有効なモデル
        _validate_model("text-embedding-3-large")
        _validate_model("text-embedding-3-small")

    def test_validate_model_invalid(self):
        """_validate_model: 無効なモデルの場合はRuntimeErrorを発生させる"""
        # 無効なモデル
        with pytest.raises(RuntimeError) as excinfo:
            _validate_model("invalid-model")
        assert "Invalid embedding model" in str(excinfo.value)

    def test_request_to_chat_ai_use_openrouter(self):
        """OpenRouterを使用するテストケース"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "openai/gpt-4o-2024-08-06"

        # OpenRouterのクライアントをモック化
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "Hi! How can I help you today?"
        mock_response.choices = [mock_choice]
        mock_response.usage.prompt_tokens = 20
        mock_response.usage.completion_tokens = 10
        mock_response.usage.total_tokens = 30
        mock_client.chat.completions.create.return_value = mock_response

        # 環境変数をモック化
        env_vars = {
            "OPENROUTER_API_KEY": "test-api-key",
        }

        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.OpenAI", return_value=mock_client):
                response, token_input, token_output, token_total = request_to_chat_ai(
                    messages=messages,
                    model=model,
                    provider="openrouter",
                )

        assert response == "Hi! How can I help you today?"
        assert token_input == 20
        assert token_output == 10
        assert token_total == 30
        mock_client.chat.completions.create.assert_called_once_with(
            model=model,
            messages=messages,
            temperature=0,
            n=1,
            seed=0,
            timeout=DEFAULT_REQUEST_TIMEOUT_SECONDS,
        )

    def test_request_to_chat_ai_use_openrouter_without_env(self):
        """OpenRouterの環境変数が設定されていない場合のテスト"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "openai/gpt-4o-2024-08-06"

        # 環境変数をクリア
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(RuntimeError) as excinfo:
                request_to_chat_ai(messages=messages, model=model, provider="openrouter")
            assert "OPENROUTER_API_KEY environment variable is not set" in str(excinfo.value)

    def test_request_to_azure_chatcompletion_missing_environment_variables(self):
        """Azure OpenAI: 環境変数が不足している場合はRuntimeErrorを発生させる"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello"},
        ]

        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(RuntimeError) as excinfo:
                request_to_azure_chatcompletion(messages)
            error_message = str(excinfo.value)
            assert "Azure OpenAI environment variables not set" in error_message
            assert "AZURE_CHATCOMPLETION_ENDPOINT" in error_message
            assert "AZURE_CHATCOMPLETION_DEPLOYMENT_NAME" in error_message
            assert "AZURE_CHATCOMPLETION_API_KEY" in error_message
            assert "AZURE_CHATCOMPLETION_VERSION" in error_message
            assert "Use AZURE_CHATCOMPLETION_* variables, not AZURE_OPENAI_*" in error_message

    def test_request_to_azure_embed_missing_environment_variables(self):
        """Azure OpenAI embedding: 環境変数が不足している場合はRuntimeErrorを発生させる"""
        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(RuntimeError) as excinfo:
                request_to_azure_embed(["test text"], "text-embedding-3-large")
            error_message = str(excinfo.value)
            assert "Azure OpenAI embedding environment variables not set" in error_message
            assert "AZURE_EMBEDDING_ENDPOINT" in error_message
            assert "AZURE_EMBEDDING_DEPLOYMENT_NAME" in error_message
            assert "AZURE_EMBEDDING_API_KEY" in error_message
            assert "AZURE_EMBEDDING_VERSION" in error_message
            assert "Use AZURE_EMBEDDING_* variables, not AZURE_OPENAI_*" in error_message

    def test_request_to_chat_ai_use_openrouter_rate_limit(self):
        """OpenRouterのレート制限エラーのテスト(送り直しの待ち時間の上限を超えたら送出する)"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "openai/gpt-4o-2024-08-06"

        # レート制限エラーの場合
        mock_client = MagicMock()
        rate_limit_error = openai.RateLimitError(
            message="Rate limit exceeded",
            response=MagicMock(),
            body=MagicMock(),
        )
        mock_client.chat.completions.create.side_effect = rate_limit_error

        env_vars = {
            "OPENROUTER_API_KEY": "test-api-key",
        }

        with (
            patch.dict(os.environ, env_vars),
            patch.object(rate_limit, "RATE_LIMIT_MAX_WAIT_SECONDS", 0),
            patch("analysis_core.services.llm.OpenAI", return_value=mock_client),
            pytest.raises(openai.RateLimitError),
        ):
            request_to_chat_ai(messages=messages, model=model, provider="openrouter")

    def test_request_to_chat_ai_use_gemini(self):
        """Geminiを使用するテストケース"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "gemini-2.5-flash"

        # google-genai SDK をモック化
        genai_module = types.SimpleNamespace()
        mock_client = MagicMock()
        mock_models = MagicMock()
        mock_client.models = mock_models
        mock_response = MagicMock()
        mock_response.text = "Hi! How can I help you today?"
        usage_metadata = MagicMock()
        usage_metadata.prompt_token_count = 20
        usage_metadata.candidates_token_count = 10
        usage_metadata.thoughts_token_count = None
        usage_metadata.total_token_count = 30
        mock_response.usage_metadata = usage_metadata
        mock_models.generate_content.return_value = mock_response
        genai_module.Client = MagicMock(return_value=mock_client)

        genai_errors = types.SimpleNamespace(ClientError=Exception, ServerError=Exception)

        env_vars = {"GEMINI_API_KEY": "test-api-key"}
        with patch.dict(os.environ, env_vars):
            with (
                patch("analysis_core.services.llm.genai", genai_module),
                patch("analysis_core.services.llm.genai_errors", genai_errors),
            ):
                response, token_input, token_output, token_total = request_to_chat_ai(
                    messages=messages, model=model, provider="gemini"
                )

        assert response == "Hi! How can I help you today?"
        assert token_input == 20
        assert token_output == 10
        assert token_total == 30
        genai_module.Client.assert_called_once_with(api_key="test-api-key")
        mock_models.generate_content.assert_called_once_with(
            model=model,
            contents=[{"role": "user", "parts": [{"text": "Hello!"}]}],
            config={
                "system_instruction": "You are a helpful assistant.",
                "http_options": {"timeout": DEFAULT_REQUEST_TIMEOUT_SECONDS * 1000},
            },
        )

    def test_request_to_chat_ai_use_gemini_without_env(self):
        """Geminiの環境変数が設定されていない場合のテスト"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "gemini-2.5-flash"

        genai_module = types.SimpleNamespace()
        genai_errors = types.SimpleNamespace(ClientError=Exception, ServerError=Exception)

        with (
            patch("analysis_core.services.llm.genai", genai_module),
            patch("analysis_core.services.llm.genai_errors", genai_errors),
            patch.dict(os.environ, {}, clear=True),
        ):
            with pytest.raises(RuntimeError) as excinfo:
                request_to_chat_ai(messages=messages, model=model, provider="gemini")
        assert "GEMINI_API_KEY environment variable is not set" in str(excinfo.value)

    def test_request_to_chat_ai_use_gemini_rate_limit(self):
        """Geminiのレート制限エラーのテスト"""
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Hello!"},
        ]
        model = "gemini-2.5-flash"

        genai_module = types.SimpleNamespace()
        mock_client = MagicMock()
        mock_models = MagicMock()
        mock_client.models = mock_models

        class RateLimitError(Exception):
            def __init__(self, message: str):
                super().__init__(message)
                self.code = 429

        mock_models.generate_content.side_effect = RateLimitError("Rate limit exceeded")
        genai_module.Client = MagicMock(return_value=mock_client)
        genai_errors = types.SimpleNamespace(ClientError=RateLimitError, ServerError=Exception)

        env_vars = {"GEMINI_API_KEY": "test-api-key"}
        with patch.dict(os.environ, env_vars):
            with (
                patch("analysis_core.services.llm.genai", genai_module),
                patch("analysis_core.services.llm.genai_errors", genai_errors),
                patch("analysis_core.services.llm.time.sleep", return_value=None),
            ):
                with pytest.raises(RuntimeError) as excinfo:
                    request_to_chat_ai(messages=messages, model=model, provider="gemini")
        assert "Gemini API rate limit exceeded" in str(excinfo.value)

    def test_request_to_embed_use_gemini(self):
        """Geminiの埋め込みを使用するテストケース"""
        args = ["hello", "world"]
        model = "models/embedding-001"

        genai_module = types.SimpleNamespace()
        mock_client = MagicMock()
        mock_models = MagicMock()
        mock_client.models = mock_models
        # google-genai (>=1.0) の embed_content は EmbedContentResponse を返す。
        # 実レスポンスは .embeddings(複数の ContentEmbedding, 各 .values)を持つので、
        # 実物と同じ形で mock する（dict ではなく object）。
        embed_content_mock = MagicMock(
            return_value=types.SimpleNamespace(
                embeddings=[types.SimpleNamespace(values=[0.1, 0.2]), types.SimpleNamespace(values=[0.3, 0.4])]
            )
        )
        mock_models.embed_content = embed_content_mock
        genai_module.Client = MagicMock(return_value=mock_client)

        env_vars = {"GEMINI_API_KEY": "test-api-key"}
        with patch.dict(os.environ, env_vars):
            with patch("analysis_core.services.llm.genai", genai_module):
                embeds = request_to_embed(args, model, provider="gemini")

        assert embeds == [[0.1, 0.2], [0.3, 0.4]]
        genai_module.Client.assert_called_once_with(api_key="test-api-key")
        # 複数テキストは 1 リクエストにまとめて送る
        embed_content_mock.assert_called_once_with(model=model, contents=["hello", "world"])

    def test_extract_embedding_values_genai_object(self):
        """extract_embedding_values: genai SDKオブジェクト（response.embedding.values）を抽出できる"""
        emb_obj = MagicMock()
        emb_obj.values = [0.1, 0.2, 0.3]
        response = MagicMock()
        response.embedding = emb_obj

        values = extract_embedding_values(response)
        assert values == [0.1, 0.2, 0.3]

    def test_extract_embedding_values_genai_embeddings_object(self):
        """extract_embedding_values: google-genai>=1.0 の EmbedContentResponse

        実 SDK は .embedding(単数) ではなく .embeddings(複数の ContentEmbedding,
        各 .values) を返す。SimpleNamespace は未設定属性を自動生成しないため、
        実レスポンスと同じく .embedding を持たない object を再現できる。
        """
        response = types.SimpleNamespace(embeddings=[types.SimpleNamespace(values=[0.1, 0.2, 0.3])])
        # 修正前はここが None になり request_to_gemini_embed が RuntimeError を投げていた
        assert not hasattr(response, "embedding")
        values = extract_embedding_values(response)
        assert values == [0.1, 0.2, 0.3]

    def test_extract_embedding_values_gemini_single_dict(self):
        """extract_embedding_values: dict形式（{'embedding': {'values': [...]}}）を抽出できる"""
        response = {"embedding": {"values": [0.4, 0.5, 0.6]}}
        values = extract_embedding_values(response)
        assert values == [0.4, 0.5, 0.6]

    def test_extract_embedding_values_gemini_batch(self):
        """extract_embedding_values: バッチ形式（{'embeddings': [{'values': [...]}, ...]}）の先頭を抽出できる"""
        response = {"embeddings": [{"values": [0.7, 0.8]}, {"values": [0.9]}]}
        values = extract_embedding_values(response)
        assert values == [0.7, 0.8]

    def test_extract_embedding_values_openai_compatible(self):
        """extract_embedding_values: OpenAI互換（{'data': [{'embedding': [...]}]}）を抽出できる"""
        response = {"data": [{"embedding": [1.0, 1.1, 1.2]}]}
        values = extract_embedding_values(response)
        assert values == [1.0, 1.1, 1.2]

    def test_extract_embedding_values_vertex_predictions(self):
        """extract_embedding_values: Vertex AI風（{'predictions': [{'embeddings': {'values': [...]}}]}）を抽出できる"""
        response = {"predictions": [{"embeddings": {"values": [2.1, 2.2, 2.3]}}]}
        values = extract_embedding_values(response)
        assert values == [2.1, 2.2, 2.3]

    def test_extract_embedding_values_vertex_predictions_alt_key(self):
        """extract_embedding_values: Vertex AI風で 'embedding' キーでも抽出できる"""
        response = {"predictions": [{"embedding": {"values": [3.1, 3.2]}}]}
        values = extract_embedding_values(response)
        assert values == [3.1, 3.2]

    def test_extract_embedding_values_missing_returns_none(self):
        """extract_embedding_values: 既知のスキーマに当てはまらない場合は None を返す"""
        response = {"foo": "bar"}  # 不明な形
        values = extract_embedding_values(response)
        assert values is None

    def test_extract_embedding_values_emb_present_but_no_values(self):
        """extract_embedding_values: 'embedding' はあっても 'values' が無い場合は None"""
        response = {"embedding": {"not_values": [9.9]}}
        values = extract_embedding_values(response)
        assert values is None

    def test_extract_embedding_values_embeddings_empty_list(self):
        """extract_embedding_values: 'embeddings' が空配列の場合は None"""
        response = {"embeddings": []}
        values = extract_embedding_values(response)
        assert values is None

    def test_extract_embedding_values_openai_data_empty(self):
        """extract_embedding_values: 'data' が空配列の場合は None"""
        response = {"data": []}
        values = extract_embedding_values(response)
        assert values is None
