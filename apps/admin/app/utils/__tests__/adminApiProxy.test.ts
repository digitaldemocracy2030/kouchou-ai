/**
 * @jest-environment node
 */
import { GET as getModels } from "@/app/api/admin/models/route";
import { GET as getConfig } from "@/app/api/admin/reports/[slug]/config/route";
import { GET as getStepJson } from "@/app/api/admin/reports/[slug]/status/step-json/route";

const originalEnv = process.env;
const fetchSpy = jest.spyOn(global, "fetch");
const models = () => getModels(new Request("http://admin.test/api/admin/models?provider=local&address=host%3A1234"));
const context = { params: Promise.resolve({ slug: "a/b" }) };

beforeEach(() => {
  fetchSpy.mockReset();
  process.env = { ...originalEnv, API_BASEPATH: "http://api.test", ADMIN_API_KEY: "admin-key" };
});
afterEach(() => {
  process.env = originalEnv;
});
afterAll(() => fetchSpy.mockRestore());

it.each([
  ["モデル一覧", models, "/admin/models?provider=local&address=host%3A1234"],
  ["レポートの設定", () => getConfig(new Request("http://admin.test/"), context), "/admin/reports/a%2Fb/config"],
  ["進捗", () => getStepJson(new Request("http://admin.test/"), context), "/admin/reports/a%2Fb/status/step-json"],
])("%s は管理キーをサーバー側で付けて中継し、ブラウザには返さない", async (_name, get, path) => {
  fetchSpy.mockResolvedValue(Response.json({ value: 1 }));
  const res = await get();

  const [url, init] = fetchSpy.mock.calls[0];
  expect(url).toBe(`http://api.test${path}`);
  expect(new Headers(init?.headers).get("x-api-key")).toBe("admin-key");
  // 進捗や設定は変わるので、古い応答を使い回さない
  expect(init?.cache).toBe("no-store");
  expect(res.headers.get("Cache-Control")).toBe("no-store");
  expect(res.status).toBe(200);
  const body = await res.text();
  expect(JSON.parse(body)).toEqual({ value: 1 });
  expect(body + JSON.stringify([...res.headers])).not.toContain("admin-key");
});

it("api の失敗は status と理由をそのまま返し、JSON でない応答でも status を保つ", async () => {
  fetchSpy.mockResolvedValueOnce(Response.json({ detail: "not found" }, { status: 404 }));
  const notFound = await models();
  expect(notFound.status).toBe(404);
  expect(await notFound.json()).toEqual({ detail: "not found" });

  fetchSpy.mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }));
  expect((await models()).status).toBe(502);
});

it("api に接続できないときは 500 にし、内部の接続先をブラウザに見せない", async () => {
  const consoleError = jest.spyOn(console, "error").mockImplementation(() => {});
  fetchSpy.mockRejectedValue(new TypeError("connect ECONNREFUSED http://api.test"));
  const res = await models();
  expect(res.status).toBe(500);
  const { detail } = await res.json();
  expect(detail).toBeTruthy();
  expect(detail).not.toContain("api.test");
  consoleError.mockRestore();
});

it.each([
  ["ADMIN_API_KEY", /ADMIN_API_KEY/],
  ["API_BASEPATH", /base URL/],
])("%s が未設定なら api を呼ばず、何が足りないかを返す", async (name, reason) => {
  process.env.NEXT_PUBLIC_ADMIN_API_KEY = "";
  process.env.NEXT_PUBLIC_API_BASEPATH = "";
  process.env[name] = "";
  const res = await models();
  expect(res.status).toBe(500);
  expect((await res.json()).detail).toMatch(reason);
  expect(fetchSpy).not.toHaveBeenCalled();
});
