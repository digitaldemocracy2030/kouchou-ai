// 通しの E2E で使う、OpenAI 互換の偽の AI。同じ入力には必ず同じ答えを返す。
// 要求された JSON の形を見て答えを決め、知らない形には 400 を返す（新しい AI の呼び出しが、
// たまたま通ってしまわないようにするため。工程を足したら ANSWERS にも足す）。
import { createHash } from "node:crypto";
import { createServer } from "node:http";

// 話題ごとに離れた埋め込みを返し、意見が話題どおりに分かれるようにする
const TOPICS = ["バス", "公園", "図書館"];

const ANSWERS = {
  extractedOpinionList: (input) => ({ extractedOpinionList: [input.trim()] }),
  "description,label": (input) => {
    const topics = TOPICS.filter((topic) => input.includes(topic));
    return { label: `${topics.join("と")}の要望`, description: `${topics.join("と")}についての意見の集まりです。` };
  },
  summary: (input) => ({
    summary: `偽のAIによる要約です。話題は${TOPICS.filter((topic) => input.includes(topic)).join("・")}です。`,
  }),
};

function embed(text) {
  const hash = createHash("sha256").update(text).digest();
  const noise = Array.from(hash, (byte) => (byte / 255 - 0.5) * 0.1);
  return [...TOPICS.map((topic) => (text.includes(topic) ? 1 : 0)), ...noise];
}

function chat(body) {
  const properties = body.response_format?.json_schema?.schema?.properties;
  const shape = properties ? Object.keys(properties).sort().join(",") : "";
  const answer = ANSWERS[shape];
  if (!answer) return null;
  const input = body.messages.findLast((message) => message.role === "user").content;
  return {
    id: "fake",
    object: "chat.completion",
    created: 0,
    model: body.model,
    choices: [
      { index: 0, finish_reason: "stop", message: { role: "assistant", content: JSON.stringify(answer(input)) } },
    ],
    usage: { prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 },
  };
}

function route(url, body) {
  if (url === "/health") return { ok: true };
  if (url === "/v1/chat/completions") return chat(body);
  if (url === "/v1/embeddings") {
    const data = [body.input].flat().map((text, index) => ({ object: "embedding", index, embedding: embed(text) }));
    return { object: "list", model: body.model, data, usage: { prompt_tokens: 1, total_tokens: 1 } };
  }
  return null;
}

createServer(async (request, response) => {
  let raw = "";
  for await (const chunk of request) raw += chunk;
  const result = route(request.url, raw ? JSON.parse(raw) : {});
  if (!result) console.error(`偽の AI が知らない要求です: ${request.url} ${raw.slice(0, 2000)}`);
  response.writeHead(result ? 200 : 400, { "content-type": "application/json" });
  response.end(JSON.stringify(result ?? { error: { message: "fake-llm: unknown request" } }));
}).listen(8080);
