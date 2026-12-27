"""最初の応答を複数のスレッドが同時に受け取っても、構造化出力の本文が失われないこと。"""

import subprocess
import sys

# SDK の型はプロセスで 1 回だけ組み立てられるので、毎回新しいプロセスで確かめる。
# llm.py の model_rebuild を外すと、このスクリプトはほぼ毎回失敗する。
SCRIPT = """
import sys, threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import openai
from pydantic import BaseModel

from analysis_core.services import llm

WORKERS = 30
CONTENT = '{"answer": "ok"}'
sys.setswitchinterval(1e-5)
received = threading.Barrier(WORKERS)


class Answer(BaseModel):
    answer: str


def respond(_request):
    received.wait(timeout=30)  # 全員が同時に最初の応答を受け取るようにする
    choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": CONTENT}}
    body = {"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [choice]}
    return httpx.Response(200, json=body)


client = openai.OpenAI(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(respond)))


def request(_):
    payload = {"model": "m", "messages": [{"role": "user", "content": "q"}], "response_format": Answer}
    return llm._parse_structured_completion(client, payload).choices[0].message.content


with ThreadPoolExecutor(WORKERS) as pool:
    contents = list(pool.map(request, range(WORKERS)))
assert contents == [CONTENT] * WORKERS, contents
"""


def test_first_concurrent_responses_keep_their_content():
    for _ in range(3):
        result = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stderr[-2000:]
