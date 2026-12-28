/**
 * @jest-environment node
 */
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { NextRequest } from "next/server";
import { POST } from "./route";

type Handler = (req: http.IncomingMessage, res: http.ServerResponse) => void;

let server: http.Server | undefined;
const pendingResponses: http.ServerResponse[] = [];

async function startApi(handler: Handler): Promise<string> {
  server = http.createServer((req, res) => {
    pendingResponses.push(res);
    handler(req, res);
  });
  await new Promise<void>((resolve) => server?.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
}

function downloadRequest(slugs = "a,b"): NextRequest {
  return new Request("http://admin.test/api/download", {
    method: "POST",
    body: JSON.stringify({ slugs }),
  }) as unknown as NextRequest;
}

const originalEnv = { ...process.env };

beforeEach(() => {
  process.env.ADMIN_API_KEY = "admin-key";
});

afterEach(async () => {
  process.env = { ...originalEnv };
  for (const res of pendingResponses.splice(0)) res.destroy();
  if (server) {
    server.closeAllConnections();
    await new Promise((resolve) => server?.close(resolve));
    server = undefined;
  }
});

it("API が理由のない失敗を返したら 500 の JSON を返す", async () => {
  process.env.API_BASEPATH = await startApi((_req, res) => {
    res.writeHead(500, { "Content-Type": "application/json" });
    res.end('{"status":"error"}');
  });

  const res = await POST(downloadRequest());

  expect(res.status).toBe(500);
  expect(await res.json()).toEqual({ message: "Build failed" });
});

it("書き出しが待ち時間の上限を超えたら、例外で落ちずに 504 の JSON を返す（s004）", async () => {
  // 本番の既定は 30 分。テストでは短くする
  process.env.CLIENT_STATIC_BUILD_TIMEOUT_SECONDS = "0.2";
  process.env.API_BASEPATH = await startApi(() => {
    // API は組み立てが終わるまで応答ヘッダーを返さない
  });

  const started = Date.now();
  const res = await POST(downloadRequest());

  expect(res.status).toBe(504);
  expect((await res.json()).message).toMatch(/待ち時間の上限（0.2 秒）内に終わりませんでした/);
  expect(Date.now() - started).toBeLessThan(5000);
});

it("API に接続できなければ、例外で落ちずに 502 の JSON を返す", async () => {
  process.env.API_BASEPATH = await startApi(() => {});
  const url = process.env.API_BASEPATH;
  server?.closeAllConnections();
  await new Promise((resolve) => server?.close(resolve));
  server = undefined;
  process.env.API_BASEPATH = url;

  const res = await POST(downloadRequest());

  expect(res.status).toBe(502);
  expect(await res.json()).toEqual({ message: "Build failed" });
});

it("undici の既定の headersTimeout（300 秒）に縛られない経路で API を呼ぶ（s004）", async () => {
  // global fetch（undici）は応答ヘッダーを 300 秒しか待たないので、5 分を超える書き出しの ZIP を
  // 受け取れない。route は node:http で呼び、待ち時間は CLIENT_STATIC_BUILD_TIMEOUT_SECONDS で決める
  const fetchSpy = jest.spyOn(global, "fetch");
  process.env.API_BASEPATH = await startApi((_req, res) => {
    res.writeHead(200, { "Content-Type": "application/zip" });
    res.end("PK");
  });

  const res = await POST(downloadRequest());
  await res.text();

  expect(fetchSpy).not.toHaveBeenCalled();
  fetchSpy.mockRestore();
});

it.each([
  ["全件（空文字）は空の配列にする", "", []],
  ["1 件", "x", ["x"]],
  ["複数", "x,y", ["x", "y"]],
])("API に管理キーと slug の配列を送り、ZIP を中継する：%s", async (_name, slugs, expected) => {
  let received = "";
  let apiRequest: http.IncomingMessage | undefined;
  process.env.API_BASEPATH = await startApi((req, res) => {
    apiRequest = req;
    req.on("data", (chunk) => {
      received += chunk;
    });
    req.on("end", () => {
      res.writeHead(200, { "Content-Type": "application/zip" });
      res.end("PK\u0003\u0004zip");
    });
  });

  const res = await POST(downloadRequest(slugs));

  expect(res.status).toBe(200);
  expect(res.headers.get("Content-Type")).toBe("application/zip");
  expect(res.headers.get("Content-Disposition")).toMatch(/^attachment; filename=kouchou-ai-.+\.zip$/);
  expect(await res.text()).toBe("PK\u0003\u0004zip");
  expect(apiRequest?.method).toBe("POST");
  expect(apiRequest?.url).toBe("/admin/reports/static-export");
  expect(apiRequest?.headers["x-api-key"]).toBe("admin-key");
  expect(apiRequest?.headers["content-type"]).toBe("application/json");
  expect(JSON.parse(received)).toEqual({ slugs: expected });
});

it("書き出さなかった slug の知らせを、そのまま渡す", async () => {
  process.env.API_BASEPATH = await startApi((_req, res) => {
    res.writeHead(200, { "Content-Type": "application/zip", "X-Skipped-Slugs": "b,%E3%81%82" });
    res.end("PK");
  });

  const res = await POST(downloadRequest("a,b,あ"));

  expect(res.status).toBe(200);
  expect(res.headers.get("X-Skipped-Slugs")).toBe("b,%E3%81%82");
  await res.text();
});

it("API が返したステータスと理由をそのまま返す", async () => {
  process.env.API_BASEPATH = await startApi((_req, res) => {
    res.writeHead(404, { "Content-Type": "application/json" });
    res.end('{"detail":"No ready public reports to export"}');
  });

  const res = await POST(downloadRequest());

  expect(res.status).toBe(404);
  expect(await res.json()).toEqual({ message: "No ready public reports to export" });
});

it("失敗の応答が途中で止まっても、待ち続けずに 500 の JSON を返す", async () => {
  process.env.API_BASEPATH = await startApi((_req, res) => {
    res.writeHead(503, { "Content-Type": "application/json" });
    res.write('{"detail":');
  });

  const started = Date.now();
  const res = await POST(downloadRequest());
  expect(Date.now() - started).toBeLessThan(8000);

  expect(res.status).toBe(500);
  expect(await res.json()).toEqual({ message: "Build failed" });
}, 15_000);

it("管理キーが無ければ、API を呼ばずに理由を返す", async () => {
  const handler = jest.fn();
  process.env.API_BASEPATH = await startApi(handler);
  process.env.ADMIN_API_KEY = "";
  process.env.NEXT_PUBLIC_ADMIN_API_KEY = "";

  const res = await POST(downloadRequest());

  expect(res.status).toBe(500);
  expect((await res.json()).message).toContain("ADMIN_API_KEY is not set");
  expect(handler).not.toHaveBeenCalled();
});
