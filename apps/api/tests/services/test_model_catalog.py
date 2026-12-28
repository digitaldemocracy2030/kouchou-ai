from datetime import date
from unittest.mock import AsyncMock, patch

import pytest

from src.services.llm_models import get_models_by_provider
from src.services.llm_pricing import LLMPricing
from src.services.model_catalog import CATALOG, enrich_models, models_for_provider, price_for_model


def _fixed_today(year, month, day):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(year, month, day)

    return FixedDate


def test_verified_openai_models_are_selectable_with_evidence(client):
    from src.routers.admin_report import verify_admin_api_key

    client.app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    try:
        response = client.get("/admin/models?provider=openai")
        assert response.status_code == 200
        rows = {row["value"]: row for row in response.json()}
        for model in ("gpt-5.6-terra", "gpt-5.6-luna"):
            assert rows[model]["verified"] is True
            assert rows[model]["available"] is True
            assert rows[model]["deprecated"] is False
            assert rows[model]["verification_source"] == (
                "https://github.com/digitaldemocracy2030/kouchou-ai/issues/912#issuecomment-6381103311"
            )
        # 提供終了のモデルは、保存済みの設定で再選択を案内できるように行を残す
        for model in ("gpt-4o-mini", "gpt-4o", "o3-mini"):
            assert rows[model]["available"] is False
            assert rows[model]["deprecated"] is True
        assert rows["o3-mini"]["verified"] is False
    finally:
        client.app.dependency_overrides.pop(verify_admin_api_key, None)


def test_first_selectable_openai_model_is_the_default():
    """管理画面は先頭の選択可能なモデルを初期値にするので、既定のモデルと揃える。"""
    from analysis_core.config import DEFAULT_CHAT_MODEL

    first = next(row for row in models_for_provider("openai", "chat") if row["available"])
    assert first["value"] == DEFAULT_CHAT_MODEL


def test_first_selectable_gemini_model_is_the_connection_check_default(client):
    """管理画面の初期値（先頭の選択可能なモデル）と、モデルを省略した接続確認で使うモデルを揃える。"""
    from src.routers.admin_report import verify_admin_api_key

    first = next(row for row in models_for_provider("gemini", "chat") if row["available"])
    assert first["value"] == "gemini-3.5-flash-lite"

    client.app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    try:
        with patch("analysis_core.services.llm.request_to_chat_ai", return_value=("ok", 0, 0, 0)) as request:
            assert client.get("/admin/environment/verify?provider=gemini").status_code == 200
    finally:
        client.app.dependency_overrides.pop(verify_admin_api_key, None)
    assert request.call_args.kwargs["model"] == first["value"]


def test_gemini_2_5_flash_is_retired_even_if_discovery_returns_it():
    """Google が別モデルへ転送している 2.5 Flash は、提供元の一覧に出てきても選べない。行は再選択の案内のために残す。"""
    rows = enrich_models("gemini", [{"value": "models/gemini-2.5-flash", "label": "Gemini 2.5 Flash"}])
    row = next(r for r in rows if r["value"] == "gemini-2.5-flash")
    assert (row["available"], row["deprecated"]) == (False, True)


def test_requested_gemini_models_are_selectable_but_unverified(monkeypatch):
    # 単価には適用期限 (valid_until) があるので、単価を確認した日に固定して実行日に依存させない
    monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(2026, 9, 8))
    for provider, ids in (("gemini", ["gemini-3.8-flash", "gemini-3.5-flash-lite"]),):
        for model in ids:
            row = next(r for r in models_for_provider(provider) if r["value"] == model)
            assert row["available"] is True
            assert row["verified"] is False
            assert row["unverified_label"] == "動作未確認"
            assert row["verification_issue"]
            assert row["price"]["source"]


def test_models_for_provider_filters_and_tags_kind():
    # kind 省略時は chat / embedding 両方を返し、各行に kind が入る
    all_openai = models_for_provider("openai")
    assert all(row.get("kind") in ("chat", "embedding") for row in all_openai)
    assert {row["value"] for row in models_for_provider("openai", "embedding")} == {
        "text-embedding-3-small",
        "text-embedding-3-large",
    }
    assert all(row["kind"] == "chat" for row in models_for_provider("openai", "chat"))
    assert "text-embedding-3-small" not in {row["value"] for row in models_for_provider("openai", "chat")}


def test_azure_exposes_chat_and_embedding_server_entries():
    chat = models_for_provider("azure", "chat")
    embedding = models_for_provider("azure", "embedding")
    assert [row["value"] for row in chat] == ["azure-server"]
    assert [row["value"] for row in embedding] == ["azure-embedding-server"]
    assert embedding[0]["selection_mode"] == "server"


def test_chat_discovery_preserves_catalog_embedding_rows():
    # チャットのライブ探索結果でも、カタログの embedding 行は温存される
    rows = enrich_models("openai", [{"value": "gpt-new", "label": "New"}])
    assert "text-embedding-3-small" in {r["value"] for r in rows}
    new = next(r for r in rows if r["value"] == "gpt-new")
    assert new["kind"] == "chat"


def test_discovery_preserves_lifecycle():
    rows = enrich_models(
        "gemini", [{"value": "models/gemini-1.5-pro", "label": "old"}, {"value": "models/new-model", "label": "New"}]
    )
    old = next(r for r in rows if r["value"] == "gemini-1.5-pro")
    new = next(r for r in rows if r["value"] == "new-model")
    assert old["available"] is False
    assert old["deprecated"] is True
    assert new["available"] is True
    assert new["verified"] is False
    assert new["price"] is None


@pytest.mark.asyncio
async def test_discovery_failure_returns_catalog_with_warning():
    with patch(
        "src.services.llm_models._discover_models_by_provider", new=AsyncMock(side_effect=ValueError("offline"))
    ):
        rows = await get_models_by_provider("gemini")
    assert any(r["value"] == "gemini-3.8-flash" for r in rows)
    assert all(r["discovery_warning"] for r in rows)


def test_normalized_price_and_unknown_are_distinct():
    assert LLMPricing.calculate_cost("gemini", "models/gemini-2.5-flash", 1000, 1000) == LLMPricing.calculate_cost(
        "gemini", "gemini-2.5-flash", 1000, 1000
    )
    assert LLMPricing.calculate_cost("openai", "unknown", 1000, 1000) is None
    assert LLMPricing.calculate_cost("openai", "gpt-4o", 0, 0) == 0
    assert LLMPricing.format_cost(None) == "料金不明"


def test_gemini_2_5_flash_price_matches_checked_official_rate():
    """gemini-2.5-flash は Gemini 1.5 Flash の旧単価（0.35 / 1.05）ではなく、確認済みの公式単価を使う。

    公式の料金ページ（Standard・有料枠）: 入力 0.30（text/image/video）/ 出力 2.50（thinking を含む）USD/100万token。
    """
    price = price_for_model("gemini", "gemini-2.5-flash")
    assert (price["input"], price["output"]) == (0.30, 2.50)
    assert price["source"] == "https://ai.google.dev/gemini-api/docs/pricing"
    assert price["checked_at"]
    # 入出力 1M/1M なら 2.80 USD（旧単価では 1.40 と半分に出ていた）
    assert LLMPricing.calculate_cost("gemini", "gemini-2.5-flash", 1_000_000, 1_000_000) == pytest.approx(2.80)


def test_catalog_price_with_source_has_checked_date():
    """出典を書いた単価には確認日も入れる（いつ時点の値かを辿れるようにする）"""
    for row in CATALOG:
        for price in (row.get("price"), row.get("next_price")):
            if price and price.get("source"):
                assert price.get("checked_at"), (row["provider"], row["value"])


def test_azure_ignores_ui_model_for_pricing(monkeypatch):
    monkeypatch.setenv("AZURE_CHATCOMPLETION_MODEL_NAME", "custom-model")
    row = models_for_provider("azure")[0]
    assert row["actual_model"] == "custom-model"
    assert row["selection_mode"] == "server"
    assert row["price"] is None
    assert LLMPricing.calculate_cost("azure", "gpt-4o", 1000, 1000) is None


def test_catalog_has_unique_ids_and_verification_evidence():
    assert len(CATALOG) == len({(r["provider"], r["value"]) for r in CATALOG})
    assert all(not r["verified"] or r.get("verification_source") for r in CATALOG)


def test_expired_price_is_unknown(monkeypatch):
    monkeypatch.setattr(
        "src.services.model_catalog.CATALOG",
        [{"provider": "test", "value": "old", "price": {"input": 1, "output": 2, "valid_until": "2000-01-01"}}],
    )
    assert price_for_model("test", "old") is None
    assert LLMPricing.calculate_cost("test", "old", 1000, 1000) is None


def test_gemini_3_8_flash_switches_to_the_announced_price_in_2027(monkeypatch):
    """公式の料金ページ（Standard・有料枠）: 2026-12-31 まで 0.75 / 3.75、2027-01-01 から 1.50 / 7.50 USD/100万token"""
    for today, expected in (((2026, 12, 31), (0.75, 3.75)), ((2027, 1, 1), (1.5, 7.5))):
        monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(*today))
        row = next(r for r in models_for_provider("gemini") if r["value"] == "gemini-3.8-flash")
        assert (row["price"]["input"], row["price"]["output"]) == expected
        assert "next_price" not in row  # 管理画面には、いま有効な単価だけを渡す
        assert LLMPricing.pricing_table()["gemini"]["gemini-3.8-flash"] == row["price"]
        assert LLMPricing.calculate_cost("gemini", "gemini-3.8-flash", 1_000_000, 1_000_000) == pytest.approx(
            sum(expected)
        )


def test_next_price_is_only_used_after_a_dated_price_and_can_expire_too(monkeypatch):
    # 切り替わる日が決まらない next_price は使われないので、書き忘れをここで見つける
    for row in CATALOG:
        if row.get("next_price"):
            assert (row.get("price") or {}).get("valid_until"), (row["provider"], row["value"])

    row = {
        "provider": "test",
        "value": "m",
        "price": {"input": 1, "output": 2, "valid_until": "2026-12-31"},
        "next_price": {"input": 3, "output": 4, "valid_until": "2027-01-31"},
    }
    monkeypatch.setattr("src.services.model_catalog.CATALOG", [row])
    monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(2027, 1, 31))
    assert price_for_model("test", "m") == row["next_price"]
    monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(2027, 2, 1))
    assert price_for_model("test", "m") is None


def test_model_stays_selectable_after_price_expires(monkeypatch):
    monkeypatch.setattr(
        "src.services.model_catalog.CATALOG",
        [
            {
                "provider": "test",
                "value": "priced",
                "available": True,
                "verified": False,
                "price": {"input": 1, "output": 2, "source": "https://example.com", "valid_until": "2026-12-31"},
            }
        ],
    )
    monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(2026, 12, 31))
    assert models_for_provider("test")[0]["price"]["source"]
    monkeypatch.setattr("src.services.model_catalog.date", _fixed_today(2027, 1, 1))
    row = models_for_provider("test")[0]
    assert row["available"] is True
    assert row["price"] is None


def test_api_delivers_verification_and_nullable_price(client):
    from src.routers.admin_report import verify_admin_api_key

    client.app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    try:
        response = client.get("/admin/models?provider=openai")
        assert response.status_code == 200
        row = next(r for r in response.json() if r["value"] == "gpt-5.6-terra")
        assert row["verified"] is True
        assert row["available"] is True
        assert row["price"]["input"] == 2
        assert client.get("/admin/llm-pricing").json()["azure"]["azure-server"] is None
    finally:
        client.app.dependency_overrides.pop(verify_admin_api_key, None)


def test_azure_explicit_prices(monkeypatch):
    monkeypatch.setenv("AZURE_CHATCOMPLETION_MODEL_NAME", "custom-model")
    monkeypatch.setenv("AZURE_CHATCOMPLETION_INPUT_PRICE", "0.5")
    monkeypatch.setenv("AZURE_CHATCOMPLETION_OUTPUT_PRICE", "2")
    assert LLMPricing.calculate_cost("azure", "ignored-ui-model", 1000, 1000) == 0.0025
    monkeypatch.setenv("AZURE_CHATCOMPLETION_INPUT_PRICE", "NaN")
    assert LLMPricing.calculate_cost("azure", "ignored-ui-model", 1000, 1000) is None


def test_report_status_persists_unknown_cost(monkeypatch):
    from src.services import report_status

    state = {"test": {}}
    monkeypatch.setattr(report_status, "_report_status", state)
    monkeypatch.setattr(report_status, "save_status", lambda: None)
    report_status.update_token_usage("test", 20, 10, 10, "new-provider", "new-model")
    assert state["test"]["estimated_cost"] is None


@pytest.mark.parametrize(
    ("address", "expected_base_url"),
    [
        ("https://gateway.example.com", "https://gateway.example.com/v1"),
        ("https://gateway.example.com:8443/", "https://gateway.example.com:8443/v1"),
        ("ollama", "http://ollama:11434/v1"),
        ("ollama:11434", "http://ollama:11434/v1"),
    ],
)
@pytest.mark.asyncio
async def test_local_models_use_pipeline_address_resolution(monkeypatch, address, expected_base_url):
    """モデル一覧はパイプライン (request_to_local_llm) と同じ接続先・認証で取得する"""
    from unittest.mock import MagicMock

    from src.services.llm_models import get_local_llm_models

    monkeypatch.setenv("LOCAL_LLM_API_KEY", "gateway-token")
    monkeypatch.delenv("LOCAL_LLM_ALLOWED_BASE_URLS", raising=False)
    client = MagicMock()
    client.models.list.return_value = MagicMock(data=[MagicMock(id="llama3")])
    with patch("src.services.llm_models.OpenAI", return_value=client) as openai_cls:
        models = await get_local_llm_models(address)

    assert models == [{"value": "llama3", "label": "llama3"}]
    openai_cls.assert_called_once_with(base_url=expected_base_url, api_key="gateway-token")


@pytest.mark.parametrize(
    ("address", "expected_api_key"),
    [
        # 許可した接続先と一致する時だけ鍵を付ける
        ("https://gateway.example.com", "gateway-token"),
        ("https://gateway.example.com/v1", "gateway-token"),
        # 入力途中・打ち間違いのアドレスには付けない
        ("https://gateway.example.co", "not-needed"),
        ("https://gateway.example.com.evil.test", "not-needed"),
        ("ollama:11434", "not-needed"),
    ],
)
@pytest.mark.asyncio
async def test_local_models_send_key_only_to_allowed_base_urls(monkeypatch, address, expected_api_key):
    """モデル一覧の自動取得は入力途中のアドレスでも走るので、LOCAL_LLM_API_KEY は許可した接続先にだけ送る"""
    from unittest.mock import MagicMock

    from src.services.llm_models import get_local_llm_models

    monkeypatch.setenv("LOCAL_LLM_API_KEY", "gateway-token")
    monkeypatch.setenv("LOCAL_LLM_ALLOWED_BASE_URLS", "https://gateway.example.com")
    client = MagicMock()
    client.models.list.return_value = MagicMock(data=[MagicMock(id="llama3")])
    with patch("src.services.llm_models.OpenAI", return_value=client) as openai_cls:
        await get_local_llm_models(address)

    assert openai_cls.call_args.kwargs["api_key"] == expected_api_key


@pytest.mark.asyncio
async def test_openrouter_labels_use_model_name(monkeypatch):
    """OpenRouter の /models は provider を返さない。name（「提供元: モデル名」）をそのままラベルにする"""
    import httpx

    from src.services.llm_models import get_openrouter_models

    payload = {
        "data": [
            {"id": "anthropic/claude-3.5-haiku", "name": "Anthropic: Claude 3.5 Haiku", "top_provider": {}},
            {"id": "example/no-name"},
        ]
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "src.services.llm_models.httpx.AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs)
    )

    models = await get_openrouter_models()

    assert models == [
        {"value": "anthropic/claude-3.5-haiku", "label": "Anthropic: Claude 3.5 Haiku"},
        {"value": "example/no-name", "label": "example/no-name"},
    ]


def test_gemini_model_discovery_keeps_server_key_out_of_url_and_logs(client, monkeypatch, caplog):
    """モデル一覧の取得で、GEMINI_API_KEY をヘッダー（x-goog-api-key）で送り、URL とログに載せない。"""
    import logging

    import httpx

    from src.routers.admin_report import verify_admin_api_key

    # 本物の鍵と同じ形（AIzaSy で始まる 39 文字）の作り物。鍵の検出に引っかからないよう分けて書く
    key = "AIza" + "Sy" + "Fake_Test_Key_Not_Real_0123456789"
    monkeypatch.setenv("GEMINI_API_KEY", key)
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(
            200,
            json={
                "models": [
                    {"name": "models/gemini-x", "displayName": "X", "supportedGenerationMethods": ["generateContent"]}
                ]
            },
        )

    real_async_client = httpx.AsyncClient

    def mocked_async_client(*args, **kwargs):
        return real_async_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("src.services.llm_models.httpx.AsyncClient", mocked_async_client)
    client.app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    try:
        # DEBUG を有効にした運用も含め、どのレベルのログにも鍵を出さない
        with caplog.at_level(logging.DEBUG):
            response = client.get("/admin/models?provider=gemini")
    finally:
        client.app.dependency_overrides.pop(verify_admin_api_key, None)

    assert response.status_code == 200
    assert any(row["value"] == "gemini-x" for row in response.json())
    assert len(sent) == 1
    assert key not in str(sent[0].url)
    assert sent[0].headers.get("x-goog-api-key") == key
    assert all(key not in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("suffix", [" ", "\n", "\r\n", "\t"])
def test_gemini_model_discovery_does_not_send_or_log_malformed_key(client, monkeypatch, caplog, suffix):
    """前後に空白や改行が付いた GEMINI_API_KEY は送らず、ログにも出さない（httpx の例外の文面に値が入るため）。"""
    import logging

    import httpx

    from src.routers.admin_report import verify_admin_api_key

    key = "AIza" + "Sy" + "Fake_Test_Key_Not_Real_0123456789"
    monkeypatch.setenv("GEMINI_API_KEY", key + suffix)
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"models": []})

    real_async_client = httpx.AsyncClient

    def mocked_async_client(*args, **kwargs):
        return real_async_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("src.services.llm_models.httpx.AsyncClient", mocked_async_client)
    client.app.dependency_overrides[verify_admin_api_key] = lambda: "test"
    try:
        with caplog.at_level(logging.DEBUG):
            response = client.get("/admin/models?provider=gemini")
    finally:
        client.app.dependency_overrides.pop(verify_admin_api_key, None)

    # 取得できなくても、サーバーの一覧に戻ってモデルは選べる
    assert response.status_code == 200
    assert response.json()
    assert sent == []
    assert all(key not in record.getMessage() for record in caplog.records)


def _mock_http(monkeypatch, respond):
    """モデル一覧の取得で外へ出る通信を差し替え、送った要求を返す"""
    import httpx

    sent = []

    def handler(request):
        sent.append(request)
        return respond(request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "src.services.llm_models.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return sent


@pytest.mark.asyncio
async def test_gemini_discovery_lists_only_text_generation_models_with_labels(monkeypatch):
    import httpx

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    models = [
        {"name": "models/new-pro", "displayName": "New Pro", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/new-nolabel", "supportedGenerationMethods": ["countTokens", "generateContent"]},
        {"name": "models/new-embed", "displayName": "Embed", "supportedGenerationMethods": ["embedContent"]},
        {"name": None, "supportedGenerationMethods": ["generateContent"]},
    ]
    sent = _mock_http(monkeypatch, lambda request: httpx.Response(200, json={"models": models}))

    rows = await get_models_by_provider("gemini")

    catalog = {row["value"] for row in models_for_provider("gemini")}
    added = {row["value"]: row for row in rows if row["value"] not in catalog}
    assert {value: row["label"] for value, row in added.items()} == {"new-pro": "New Pro", "new-nolabel": "new-nolabel"}
    # カタログに無いモデルは、選べるが動作未確認として出す
    for row in added.values():
        assert (row["provider"], row["available"], row["deprecated"], row["verified"]) == ("gemini", True, False, False)
    # 応答しない相手でモデル選択の画面を待たせ続けない
    assert all(request.extensions["timeout"]["read"] for request in sent)


@pytest.mark.asyncio
async def test_gemini_without_key_shows_the_catalog_without_sending(monkeypatch):
    import httpx

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    sent = _mock_http(monkeypatch, lambda request: httpx.Response(500))

    rows = await get_models_by_provider("gemini")

    assert sent == []
    assert [row["value"] for row in rows] == [row["value"] for row in models_for_provider("gemini")]


@pytest.mark.parametrize("provider", ["gemini", "openrouter"])
@pytest.mark.parametrize(
    ("status", "payload"), [(500, {"models": [], "data": []}), (200, {"error": "形式が違う"}), (200, None)]
)
@pytest.mark.asyncio
async def test_unusable_discovery_response_falls_back_to_the_catalog(monkeypatch, provider, status, payload):
    """取得に失敗したことが分かる注意を付けて、登録済みの一覧を出す"""
    import httpx

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    sent = _mock_http(monkeypatch, lambda request: httpx.Response(status, json=payload))

    rows = await get_models_by_provider(provider)

    assert len(sent) == 1
    assert sent[0].extensions["timeout"]["read"]
    assert [row["value"] for row in rows] == [row["value"] for row in models_for_provider(provider)]
    assert all(row["discovery_warning"] for row in rows)


@pytest.mark.parametrize(
    ("address", "host"), [("gateway.example.com:8443", "gateway.example.com"), (None, "localhost")]
)
@pytest.mark.asyncio
async def test_local_discovery_asks_the_address_entered_in_the_form(monkeypatch, address, host):
    from types import SimpleNamespace

    asked = []

    def fake_openai(base_url, api_key):
        asked.append(base_url)
        models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id="llama3")]))
        return SimpleNamespace(models=models)

    monkeypatch.setattr("src.services.llm_models.OpenAI", fake_openai)

    rows = await get_models_by_provider("local", address)

    assert len(asked) == 1
    assert asked[0].startswith(f"http://{host}:")
    assert "llama3" in {row["value"] for row in rows}


@pytest.mark.asyncio
async def test_unknown_provider_and_unreachable_local_llm_are_errors(monkeypatch):
    def unreachable(**kwargs):
        raise ConnectionError("down")

    monkeypatch.setattr("src.services.llm_models.OpenAI", unreachable)
    with pytest.raises(ValueError, match="unknown-provider"):
        await get_models_by_provider("unknown-provider")
    with pytest.raises(ValueError, match="down"):
        await get_models_by_provider("local", "localhost:11434")


@pytest.mark.asyncio
async def test_azure_rows_show_the_server_deployment_and_stay_selectable(monkeypatch):
    monkeypatch.setenv("AZURE_CHATCOMPLETION_MODEL_NAME", "chat-model")
    monkeypatch.setenv("AZURE_EMBEDDING_DEPLOYMENT_NAME", "embedding-deployment")

    chat, embedding = await get_models_by_provider("azure")

    assert (chat["kind"], chat["actual_model"]) == ("chat", "chat-model")
    assert (embedding["kind"], embedding["actual_model"]) == ("embedding", "embedding-deployment")
    for row in (chat, embedding):
        assert (row["provider"], row["available"], row["deprecated"], row["verified"]) == ("azure", True, False, False)
        assert row["label"] and row["description"]

    monkeypatch.delenv("AZURE_EMBEDDING_DEPLOYMENT_NAME")
    assert models_for_provider("azure", "embedding")[0]["actual_model"] is None


def test_pricing_table_matches_the_price_used_for_estimates(monkeypatch):
    monkeypatch.setenv("AZURE_CHATCOMPLETION_MODEL_NAME", "custom-model")
    monkeypatch.setenv("AZURE_CHATCOMPLETION_INPUT_PRICE", "0")
    monkeypatch.setenv("AZURE_CHATCOMPLETION_OUTPUT_PRICE", "2")

    table = LLMPricing.pricing_table()

    assert set(table) == {"openai", "azure", "gemini", "openrouter", "local"}
    azure = table["azure"]["azure-server"]
    assert (azure["input"], azure["output"]) == (0, 2)
    for row in CATALOG:
        assert table[row["provider"]][row["value"]] == price_for_model(row["provider"], row["value"])
    assert any(price for price in table["openai"].values())


def test_cost_is_unknown_when_a_higher_long_context_rate_may_apply(monkeypatch):
    """合計の入力トークンが 1 回あたりの上限を超えたら、安い基本単価での見積もりを出さない"""
    price = {"input": 1, "output": 2, "max_input_tokens_per_request": 1000}
    monkeypatch.setattr("src.services.llm_pricing.price_for_model", lambda provider, model: price)

    assert LLMPricing.calculate_cost("gemini", "m", 1000, 10) == pytest.approx(0.00102)
    assert LLMPricing.calculate_cost("gemini", "m", 1001, 10) is None
