"""ポンチ絵（概念図）の生成: 外部へ送る資料の中身と、画像 API の応答の検査。"""

import base64
import json

import httpx
import pytest
from openai import AsyncOpenAI, OpenAIError

from src.services import report_ponchie
from src.services.report_ponchie import generate_ponchie_png, load_ponchie_prompt

PNG = report_ponchie.PNG_SIGNATURE + b"body"


def _material(tmp_path, result) -> dict:
    """プロンプトに載る資料（JSON）を取り出す"""
    path = tmp_path / "hierarchical_result.json"
    path.write_text(json.dumps(result), encoding="utf-8")
    prompt = load_ponchie_prompt(path)
    return json.loads(prompt[prompt.index("{") :])


def _topic(label, value, level=1):
    return {"level": level, "label": label, "value": value}


def test_sends_the_eight_largest_top_level_topics(tmp_path):
    clusters = [_topic(f"論点{n}", n) for n in (3, 10, 1, 7, 5, 9, 2, 8, 4, 6)]
    clusters += [_topic("下位", 99, level=2), _topic("", 98), _topic("件数なし", None)]

    material = _material(tmp_path, {"config": {"question": "問い"}, "overview": "全体の概要", "clusters": clusters})

    assert material == {
        "題名": "問い",
        "概要": "全体の概要",
        "論点": [f"論点{n}" for n in (10, 9, 8, 7, 6, 5, 4, 3)],
    }


def test_long_texts_are_cut_and_missing_ones_are_filled(tmp_path):
    long_topic = [_topic("あ" * 500, 1)]

    cut = _material(tmp_path, {"config": {"question": "い" * 500}, "overview": "う" * 5000, "clusters": long_topic})
    assert [len(cut["題名"]), len(cut["概要"]), len(cut["論点"][0])] == [160, 800, 120]

    named = _material(tmp_path, {"config": {"name": "入力名"}, "clusters": long_topic})
    assert named["題名"] == "入力名"
    assert named["概要"] == ""
    assert _material(tmp_path, {"clusters": long_topic})["題名"] == "広聴AIレポート"


@pytest.mark.parametrize("result", [{}, {"clusters": []}, {"clusters": [_topic("下位だけ", 1, level=2)]}])
def test_report_without_top_level_topics_is_rejected(tmp_path, result):
    with pytest.raises(ValueError, match="no top-level topics"):
        _material(tmp_path, result)


@pytest.fixture
def image_api(monkeypatch):
    """本物の OpenAI クライアントを使い、通信だけを偽の応答に差し替える"""
    sent: list[httpx.Request] = []
    reply = {"status": 200, "json": {"created": 1, "data": [{"b64_json": base64.b64encode(PNG).decode()}]}}

    def handler(request):
        sent.append(request)
        return httpx.Response(reply["status"], json=reply["json"])

    def client(**kwargs):
        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(report_ponchie, "AsyncOpenAI", client)
    # 環境変数の接続先・鍵ではなく、OpenAI 本体と引数の鍵を使う
    monkeypatch.setenv("OPENAI_BASE_URL", "https://proxy.invalid/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-key")
    return sent, reply


@pytest.mark.asyncio
async def test_requests_one_landscape_png_with_the_given_key_and_model(image_api):
    sent, _ = image_api

    assert await generate_ponchie_png("描いて", "image-key", "image-model") == PNG

    assert len(sent) == 1
    assert str(sent[0].url) == "https://api.openai.com/v1/images/generations"
    assert sent[0].headers["authorization"] == "Bearer image-key"
    assert json.loads(sent[0].content) == {
        "model": "image-model",
        "prompt": "描いて",
        "n": 1,
        "size": "1536x1024",
        "output_format": "png",
    }


@pytest.mark.asyncio
async def test_failed_generation_is_not_retried(image_api):
    """画像生成は 1 回ごとに課金されるので、失敗しても自動で送り直さない"""
    sent, reply = image_api
    reply.update(status=500, json={"error": {"message": "failed"}})

    with pytest.raises(OpenAIError):
        await generate_ponchie_png("描いて", "image-key", "image-model")
    assert len(sent) == 1


@pytest.mark.parametrize(
    "data",
    [
        [],
        [{"b64_json": None}],
        [{"b64_json": base64.b64encode(PNG).decode() + "!"}],
        [{"b64_json": base64.b64encode(b"<svg></svg>").decode()}],
    ],
    ids=["データなし", "画像なし", "base64でない", "PNGでない"],
)
@pytest.mark.asyncio
async def test_unusable_images_are_rejected(image_api, data):
    _, reply = image_api
    reply["json"] = {"created": 1, "data": data}

    with pytest.raises(ValueError):
        await generate_ponchie_png("描いて", "image-key", "image-model")


@pytest.mark.parametrize("size", [30, 31, 32])
@pytest.mark.asyncio
async def test_size_limit_accepts_exactly_the_maximum(image_api, monkeypatch, size):
    monkeypatch.setattr(report_ponchie, "MAX_IMAGE_BYTES", size)
    _, reply = image_api

    def respond_with(length):
        image = PNG.ljust(length, b"x")
        reply["json"] = {"created": 1, "data": [{"b64_json": base64.b64encode(image).decode()}]}
        return image

    assert await generate_ponchie_png("描いて", "k", "m") == PNG  # 上限より小さい画像
    image = respond_with(size)
    assert await generate_ponchie_png("描いて", "k", "m") == image
    respond_with(size + 1)
    with pytest.raises(ValueError):
        await generate_ponchie_png("描いて", "k", "m")
