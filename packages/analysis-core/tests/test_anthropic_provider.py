"""provider=anthropic（Claude）のテスト。

本物の SDK に偽の HTTP 応答を返し、送った内容・応答の扱い・送り直しの回数を確かめる。外部には接続しない。
"""

import importlib
import json
import subprocess
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

anthropic = pytest.importorskip("anthropic")
import httpx2  # noqa: E402  anthropic の SDK の依存

from analysis_core import __main__ as cli  # noqa: E402
from analysis_core import translate  # noqa: E402
from analysis_core.core.orchestration import get_specs_path_for_mode, load_specs  # noqa: E402
from analysis_core.orchestrator import PipelineOrchestrator  # noqa: E402
from analysis_core.services import anthropic_chat, llm, rate_limit  # noqa: E402
from analysis_core.steps._labelling import LabellingBatchError, run_labelling_batch  # noqa: E402
from analysis_core.steps.hierarchical_initial_labelling import LabellingFromat as InitialLabel  # noqa: E402
from analysis_core.steps.hierarchical_merge_labelling import LabellingFromat as MergeLabel  # noqa: E402
from analysis_core.steps.hierarchical_overview import OverviewResponse  # noqa: E402
from analysis_core.steps.hierarchical_translation import TRANSLATION_SCHEMA  # noqa: E402
from analysis_core.steps.llm_grouping import GroupAssignmentResponse, GroupDiscoveryResponse  # noqa: E402
from analysis_core.steps.opinion_classification import build_response_model  # noqa: E402
from analysis_core.steps.opinion_stance import StanceResponse  # noqa: E402

extraction_module = importlib.import_module("analysis_core.steps.extraction")
ExtractionResponse = extraction_module.ExtractionResponse
MESSAGES = [{"role": "system", "content": "指示"}, {"role": "user", "content": "回答"}]
MODEL = "claude-haiku-5-5"


def message(text='{"extractedOpinionList": ["意見"]}', stop_reason="end_turn", thinking=False, usage=None, **extra):
    content = [{"type": "text", "text": text}] if text is not None else []
    if thinking:
        content.insert(0, {"type": "thinking", "thinking": "", "signature": "s"})
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": usage or {"input_tokens": 10, "output_tokens": 5},
        **extra,
    }


def api_error(status, type_, text="x", error_code=None):
    error = {"type": type_, "message": text}
    if error_code:
        error["details"] = {"error_code": error_code}
    return status, {"type": "error", "error": error}


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    for name in ("USER_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setattr(anthropic_chat, "_http_client", None)
    monkeypatch.setattr(rate_limit, "RATE_LIMIT_PAUSE_SECONDS", 0)
    monkeypatch.setattr(rate_limit, "RATE_LIMIT_MIN_BACKOFF_SECONDS", 0)
    monkeypatch.setattr(rate_limit, "RATE_LIMIT_MAX_WAIT_SECONDS", 3)  # 誤って送り直し続けた時に早く失敗させる
    rate_limit.reset_rate_limiter()
    yield
    rate_limit.reset_rate_limiter()


@pytest.fixture
def api(monkeypatch):
    """偽の Anthropic API。responses を順に返し、最後の 1 つは繰り返す。送られた要求は requests に入る。"""

    class Api:
        responses = [message()]
        requests = []

        def handle(self, request):
            self.requests.append(request)
            response = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
            status, body = response if isinstance(response, tuple) else (200, response)
            # retry-after-ms は、SDK 自身の再試行の待ち時間を縮めるため
            return httpx2.Response(status, json=body, headers={"retry-after-ms": "1"})

        def body(self, index=0):
            return json.loads(self.requests[index].content)

    fake = Api()
    fake.requests = []
    default_client = anthropic.DefaultHttpxClient
    monkeypatch.setattr(
        anthropic,
        "DefaultHttpxClient",
        lambda **kwargs: default_client(transport=httpx2.MockTransport(fake.handle), **kwargs),
    )
    return fake


def ask(schema=ExtractionResponse, **kwargs):
    return llm.request_to_chat_ai(MESSAGES, model=MODEL, json_schema=schema, provider="anthropic", **kwargs)


# --- 送る内容 ---


def test_request_separates_system_and_sends_the_schema(api):
    text, *usage = ask()

    assert json.loads(text) == {"extractedOpinionList": ["意見"]}
    assert usage == [10, 5, 15]
    body = api.body()
    assert body["system"] == "指示"
    assert body["messages"] == [{"role": "user", "content": "回答"}]
    assert body["model"] == MODEL
    schema = body["output_config"]["format"]["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["extractedOpinionList"]
    assert body.keys() == {"model", "max_tokens", "messages", "system", "output_config"}


def test_user_api_key_wins_over_the_environment(api):
    ask(user_api_key="sk-ant-user-key")
    assert "sk-ant-user-key" in str(api.requests[0].headers.raw)
    assert "sk-ant-test-key" not in str(api.requests[0].headers.raw)


def test_plain_text_request_has_no_schema(api):
    api.responses = [message("こんにちは")]
    assert ask(schema=None)[0] == "こんにちは"
    assert "output_config" not in api.body()


def test_json_mode_without_schema_is_rejected_before_sending(api):
    with pytest.raises(ValueError, match="スキーマ"):
        ask(schema=None, is_json=True)
    with pytest.raises(ValueError, match="スキーマ"):
        ask(schema={"type": "json_object"})
    assert api.requests == []


SCHEMAS = {
    "extraction": ExtractionResponse,
    "initial_label": InitialLabel,
    "merge_label": MergeLabel,
    "overview": OverviewResponse,
    "group_discovery": GroupDiscoveryResponse,
    "group_assignment": GroupAssignmentResponse,
    "classification": build_response_model(["PROBLEM", "PROPOSAL"]),
    "stance": StanceResponse,
    "translation": TRANSLATION_SCHEMA,
}
# https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules で使えないとされるもの
UNSUPPORTED_KEYWORDS = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"} | {
    "minLength",
    "maxLength",
    "maxItems",
    "uniqueItems",
    "nullable",
}


@pytest.mark.parametrize("name", SCHEMAS)
def test_every_step_sends_a_supported_schema(api, name):
    api.responses = [message("{}")]
    try:
        ask(schema=SCHEMAS[name])
    except ValueError:
        pass  # 応答 {} はスキーマに合わない。ここで見るのは送った内容だけ
    sent = api.body()["output_config"]["format"]["schema"]

    def check(schema):
        assert UNSUPPORTED_KEYWORDS.isdisjoint(schema)
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
        children = [*schema.get("properties", {}).values(), *schema.get("$defs", {}).values()]
        children += schema.get("anyOf", []) + ([schema["items"]] if "items" in schema else [])
        for child in children:
            check(child)

    check(sent)


# --- 応答の扱い ---


def test_reads_the_text_after_a_thinking_block(api):
    api.responses = [message(thinking=True)]
    assert json.loads(ask()[0]) == {"extractedOpinionList": ["意見"]}


def test_input_tokens_include_the_cache(api):
    usage = {
        "input_tokens": 1,
        "cache_creation_input_tokens": 20,
        "cache_read_input_tokens": 300,
        "output_tokens": 4000,
    }
    api.responses = [message(usage=usage)]
    assert ask()[1:] == (321, 4000, 4321)


REFUSAL = message(
    None, "refusal", stop_details={"type": "refusal", "category": "bio", "explanation": "回答についての説明"}
)
PARTIAL_REFUSAL = message('{"extractedOpinionList": ["途中', "refusal", stop_details=None)


@pytest.mark.parametrize("refusal", [REFUSAL, PARTIAL_REFUSAL])
def test_refusal_excludes_only_that_comment(api, refusal):
    api.responses = [refusal, message()]
    config = {}

    results = extraction_module.extract_batch(
        ["a", "b"], "p", MODEL, 1, "anthropic", config=config, comment_ids=["1", "2"]
    )

    assert results == [[], ["意見"]]
    assert config["extraction_blocked_comment_ids"] == ["1"]
    assert len(api.requests) == 2  # 拒否は送り直さない


def test_refusal_message_has_the_category_but_not_the_explanation(api):
    api.responses = [REFUSAL]
    with pytest.raises(llm.LLMSafetyBlockError, match="category=bio") as error:
        ask()
    assert "説明" not in str(error.value)


MALFORMED = {
    "max_tokens": message('{"extractedOpinionList": ["途中', "max_tokens"),
    "context_window": message(None, "model_context_window_exceeded"),
    "schema_enforcement_failed": message(None, "schema_enforcement_failed"),
    "schema_mismatch": message('{"other": 1}'),
    "no_text": message(None),
}


@pytest.mark.parametrize("name", MALFORMED)
def test_extraction_resends_a_malformed_response_and_counts_all_tokens(api, name):
    api.responses = [MALFORMED[name], MALFORMED[name], message()]
    items, *usage = extraction_module.extract_arguments("a", "p", MODEL, "anthropic")
    assert items == ["意見"]
    assert usage == [30, 15, 45]
    assert len(api.requests) == 3


@pytest.mark.parametrize("name", MALFORMED)
def test_extraction_gives_up_after_three_malformed_responses(api, name):
    api.responses = [MALFORMED[name]]
    config = {}
    with pytest.raises(extraction_module.ExtractionBatchError):
        extraction_module.extract_batch(["a"], "p", MODEL, 1, "anthropic", config=config)
    assert len(api.requests) == 3
    assert config["total_token_usage"] == 45


def test_tokens_are_counted_when_the_resend_hits_an_api_error(api):
    api.responses = [MALFORMED["max_tokens"], api_error(401, "authentication_error")]
    config = {}
    with pytest.raises(extraction_module.ExtractionBatchError, match="API キーが無効"):
        extraction_module.extract_batch(["a"], "p", MODEL, 1, "anthropic", config=config)
    assert config["total_token_usage"] == 15


def test_tokens_are_counted_when_the_resend_is_refused(api):
    api.responses = [MALFORMED["max_tokens"], REFUSAL]
    config = {}
    assert extraction_module.extract_batch(["a"], "p", MODEL, 1, "anthropic", config=config) == [[]]
    assert config["total_token_usage"] == 15


@pytest.mark.parametrize("name", ["max_tokens", "schema_mismatch"])
def test_labelling_resends_a_malformed_response_and_counts_its_tokens(api, name):
    api.responses = [MALFORMED[name], message('{"label": "l", "description": "d"}')]
    config = {}
    results = run_labelling_batch(lambda _: ask(schema=InitialLabel)[0], ["1"], 1, "stage", config=config)
    assert json.loads(results[0]) == {"label": "l", "description": "d"}
    assert config["total_token_usage"] == 15  # 成功した分は、各工程の process が自分で数える


def test_labelling_reports_a_refusal_as_a_failure(api):
    api.responses = [REFUSAL]
    with pytest.raises(LabellingBatchError, match="LLMSafetyBlockError"):
        run_labelling_batch(lambda _: ask(schema=InitialLabel), ["1"], 1, "stage")
    assert len(api.requests) == 1


def test_unknown_stop_reason_is_reported(api):
    api.responses = [message(stop_reason="pause_turn")]
    with pytest.raises(ValueError, match="pause_turn"):
        ask()


# --- API のエラーと送り直し ---


@pytest.fixture
def sleepers(monkeypatch):
    """送り直しの前に待ったモジュールの名前（共通処理か SDK かを見分ける）。実際には待たない。"""
    names = []
    monkeypatch.setattr(rate_limit.time, "sleep", lambda _: names.append(sys._getframe(1).f_globals["__name__"]))
    return names


def test_rate_limit_is_resent_only_by_the_shared_handler(api, sleepers):
    limited = api_error(429, "rate_limit_error")
    api.responses = [limited, limited, message()]
    assert ask()[1] == 10
    assert len(api.requests) == 3
    assert sleepers == [rate_limit.__name__] * 2


def test_monthly_spend_limit_is_not_resent(api):
    api.responses = [api_error(429, "rate_limit_error", error_code="enforced_spend_limit_reached")]
    with pytest.raises(extraction_module.ExtractionBatchError, match="月の利用上限.*クレジット残高"):
        extraction_module.extract_batch(["a"], "p", MODEL, 1, "anthropic")
    assert len(api.requests) == 1


@pytest.mark.parametrize(("status", "type_"), [(400, "invalid_request_error"), (402, "billing_error")])
def test_low_credit_balance_stops_at_once_and_mentions_the_balance(api, caplog, status, type_):
    api.responses = [api_error(status, type_, "Your credit balance is too low to access the Anthropic API.")]
    with pytest.raises(extraction_module.ExtractionBatchError, match="クレジット残高"):
        extraction_module.extract_batch(["a"], "p", MODEL, 1, "anthropic")
    assert len(api.requests) == 1
    assert "credit balance is too low" in caplog.text


def test_billing_hint_is_not_shown_for_other_providers():
    error = extraction_module.ExtractionBatchError({0: "BadRequestError"}, provider="openai")
    assert "クレジット残高" not in str(error)


def test_overloaded_is_left_to_the_sdk(api, sleepers):
    api.responses = [api_error(529, "overloaded_error")]
    with pytest.raises(anthropic.OverloadedError):
        ask()
    assert len(api.requests) == 3  # 初回 + SDK の既定の再試行 2 回
    assert rate_limit.__name__ not in sleepers


def test_first_responses_can_be_parsed_concurrently():
    """SDK の応答の型が、並列の最初の応答でも正しく組み立てられる（llm.py の model_rebuild と同じ問題の確認）。"""
    code = f"""
        import json, threading
        import anthropic, httpx2
        from analysis_core.services import anthropic_chat
        from analysis_core.services.llm import request_to_chat_ai
        body = {message(thinking=True)!r}
        n = 16
        barrier = threading.Barrier(n)
        def respond(request):
            barrier.wait()
            return httpx2.Response(200, json=body)
        anthropic_chat._http_client = httpx2.Client(transport=httpx2.MockTransport(respond))
        failures = []
        def run():
            try:
                text = request_to_chat_ai([{{"role": "user", "content": "a"}}], "{MODEL}", provider="anthropic")[0]
                assert json.loads(text)
            except BaseException as error:
                failures.append(repr(error))
        threads = [threading.Thread(target=run) for _ in range(n)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert not failures, failures
    """
    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


# --- 開始時の検証 ---


def _config(**overrides):
    return {
        "name": "report",
        "input": "input",
        "question": "q",
        "provider": "anthropic",
        "model": MODEL,
        "is_embedded_at_local": True,
        **overrides,
    }


def _start(tmp_path, entrypoint, config, **kwargs):
    inputs, outputs = tmp_path / "inputs", tmp_path / "outputs"
    inputs.mkdir()
    outputs.mkdir()
    (inputs / "input.csv").write_text("comment-id,comment-body\nc1,opinion\n")
    if entrypoint == "from_dict":
        return PipelineOrchestrator.from_dict(config, output_base_dir=outputs, input_base_dir=inputs)
    path = tmp_path / "report.json"
    path.write_text(json.dumps(config))
    return PipelineOrchestrator.from_config(
        path, skip_interaction=True, output_base_dir=outputs, input_base_dir=inputs, **kwargs
    )


entrypoints = pytest.mark.parametrize("entrypoint", ["from_config", "from_dict"])


@entrypoints
def test_valid_settings_start(tmp_path, api, entrypoint):
    _start(tmp_path, entrypoint, _config())
    assert api.requests == []


@entrypoints
def test_missing_sdk_stops_with_the_install_command(tmp_path, monkeypatch, entrypoint):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(RuntimeError, match=r"pip install 'kouchou-ai-analysis-core\[anthropic"):
        _start(tmp_path, entrypoint, _config())


@entrypoints
def test_missing_key_stops(tmp_path, monkeypatch, entrypoint):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        _start(tmp_path, entrypoint, _config())


@entrypoints
def test_api_embedding_stops(tmp_path, entrypoint):
    with pytest.raises(RuntimeError, match="is_embedded_at_local"):
        _start(tmp_path, entrypoint, _config(is_embedded_at_local=False))


@entrypoints
def test_missing_local_embedding_dependency_stops(tmp_path, monkeypatch, entrypoint):
    monkeypatch.setattr(anthropic_chat, "_is_installed", lambda module: module != "sentence_transformers")
    with pytest.raises(RuntimeError, match="埋め込みを計算するための依存"):
        _start(tmp_path, entrypoint, _config())


@entrypoints
def test_omitted_model_stops(tmp_path, entrypoint):
    config = _config()
    del config["model"]
    with pytest.raises(RuntimeError, match="model: gpt-"):
        _start(tmp_path, entrypoint, config)


@entrypoints
def test_one_step_with_another_model_stops_with_its_name(tmp_path, entrypoint):
    with pytest.raises(RuntimeError, match=r"項目: hierarchical_overview\.model: gpt-5\.6-luna$"):
        _start(tmp_path, entrypoint, _config(hierarchical_overview={"model": "gpt-5.6-luna"}))


@entrypoints
@pytest.mark.parametrize("model", [None, ""])
def test_step_with_an_empty_model_stops(tmp_path, entrypoint, model):
    with pytest.raises(RuntimeError, match=r"hierarchical_overview\.model"):
        _start(tmp_path, entrypoint, _config(hierarchical_overview={"model": model}))


def test_steps_that_do_not_run_are_not_checked(tmp_path):
    config = _config(is_embedded_at_local=False, hierarchical_overview={"model": "gpt-5.6-luna"})
    _start(tmp_path, "from_config", config, only="extraction")


def test_embedding_request_is_refused():
    with pytest.raises(NotImplementedError, match="is_embedded_at_local"):
        llm.request_to_embed(["a"], "m", provider="anthropic")


@pytest.mark.parametrize(
    ("missing", "expected"), [("sdk", "pip install"), ("key", "ANTHROPIC_API_KEY"), ("model", "Claude のモデル ID")]
)
def test_translate_explains_what_is_missing(tmp_path, monkeypatch, capsys, missing, expected):
    if missing == "sdk":
        monkeypatch.setitem(sys.modules, "anthropic", None)
    elif missing == "key":
        monkeypatch.delenv("ANTHROPIC_API_KEY")
    result = {
        "config": {"provider": "anthropic", "model": "gpt-5.6-luna" if missing == "model" else MODEL, "question": "q"},
        "overview": "概要",
        "clusters": [],
        "arguments": [],
    }
    path = tmp_path / "hierarchical_result.json"
    path.write_text(json.dumps(result), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["kouchou-translate", "--result", str(path), "--languages", "en"])
    assert translate.main() == 1
    assert expected in capsys.readouterr().err


# --- CLI を最後まで ---


def _answer(body):
    """送られたスキーマを見て、その工程の応答を返す。"""
    properties = body["output_config"]["format"]["schema"]["properties"]
    if "extractedOpinionList" in properties:
        return {"extractedOpinionList": [body["messages"][0]["content"]]}
    if "summary" in properties:
        return {"summary": "全体の要約"}
    return {"label": "グループ名", "description": "グループの説明"}


@pytest.fixture
def api_server(monkeypatch):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            requests.append((self.path, body))
            payload = json.dumps(message(json.dumps(_answer(body), ensure_ascii=False), thinking=True)).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    yield requests
    server.shutdown()
    server.server_close()


def test_cli_runs_to_the_end(tmp_path, monkeypatch, api_server):
    count = 12
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    rows = "".join(f"{i},回答{i}\n" for i in range(count))
    (inputs / "input.csv").write_text("comment-id,comment-body\n" + rows, encoding="utf-8")
    config = tmp_path / "report.json"
    settings = _config(hierarchical_clustering={"cluster_nums": [2, 4]}, extraction={"limit": count, "workers": 2})
    config.write_text(json.dumps(settings), encoding="utf-8")

    def embed(args):
        return [[float(hash_), float(hash_ % 3), float(hash_ % 5), 1.0] for hash_ in (sum(a.encode()) for a in args)]

    monkeypatch.setattr(llm, "request_to_local_embed", embed)
    argv = ["kouchou-analyze", "--config", str(config), "--skip-interaction", "--without-html"]
    argv += ["--output-dir", str(tmp_path / "outputs"), "--input-dir", str(inputs)]
    monkeypatch.setattr(sys, "argv", argv)

    assert not cli.main()

    report = tmp_path / "outputs" / "report"
    result = json.loads((report / "hierarchical_result.json").read_text(encoding="utf-8"))
    assert len(result["arguments"]) == count
    assert result["overview"] == "全体の要約"
    assert f"Anthropic API ({MODEL})を用いて" in result["config"]["intro"]
    assert {path for path, _ in api_server} == {"/v1/messages"}
    status = json.loads((report / "hierarchical_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "completed"
    assert status["total_token_usage"] == 15 * len(api_server)
    assert "sk-ant-test-key" not in (report / "hierarchical_status.json").read_text(encoding="utf-8")


def test_llm_steps_in_the_specs_are_all_checked():
    """specs に LLM を使う工程が増えたら、その工程の model も検証に入る。"""
    from analysis_core.core.orchestration import validate_chat_models

    for mode in ("hierarchical", "llm_grouping"):
        specs = load_specs(get_specs_path_for_mode(mode))
        for step in (spec["step"] for spec in specs if spec.get("use_llm")):
            with pytest.raises(RuntimeError, match=f"{step}.model"):
                validate_chat_models({"provider": "anthropic", "model": MODEL, step: {"model": "gpt-x"}}, None, specs)
