/**
 * @jest-environment node
 */
import { NextRequest } from "next/server";
import { middleware } from "./middleware";

const basic = (credentials: string) => `Basic ${Buffer.from(credentials).toString("base64")}`;

const request = (authorization?: string, path = "/") =>
  new NextRequest(`http://localhost:4000${path}`, {
    headers: authorization === undefined ? {} : { authorization },
  });

describe("admin middleware の Basic 認証", () => {
  const originalEnv = process.env;

  beforeEach(() => {
    process.env = { ...originalEnv, BASIC_AUTH_USERNAME: "admin", BASIC_AUTH_PASSWORD: "p@ss:word" };
  });

  afterEach(() => {
    process.env = originalEnv;
  });

  it("':' を含むパスワードでも、正しい資格情報なら通す", () => {
    const res = middleware(request(basic("admin:p@ss:word")));
    expect(res.status).toBe(200);
    expect(res.headers.get("x-middleware-next")).toBe("1");
  });

  it("パスワードの前半だけ一致する資格情報は 401 にする", () => {
    expect(middleware(request(basic("admin:p@ss"))).status).toBe(401);
  });

  it("誤ったパスワードは 401 にする", () => {
    expect(middleware(request(basic("admin:wrong"))).status).toBe(401);
  });

  it.each([["Basic"], ["Basic "], ["Bearer token"], ["garbage"], [basic("no-colon")]])(
    "不正な Authorization ヘッダー %p は 500 ではなく 401 にする",
    (authorization) => {
      expect(middleware(request(authorization)).status).toBe(401);
    },
  );

  it("Authorization ヘッダーがなければ 401 にする", () => {
    const res = middleware(request());
    expect(res.status).toBe(401);
    // このヘッダーがないと、ブラウザは資格情報の入力欄を出さず、正しい利用者も入れない
    expect(res.headers.get("WWW-Authenticate")).toMatch(/^Basic realm=/);
  });

  it("ユーザー名だけが違う資格情報は 401 にする", () => {
    expect(middleware(request(basic("other:p@ss:word"))).status).toBe(401);
  });

  it("中身が正しくても、スキームが Basic でなければ 401 にする", () => {
    const credentials = basic("admin:p@ss:word").replace("Basic", "Bearer");
    expect(middleware(request(credentials)).status).toBe(401);
  });

  it("死活監視だけを資格情報なしで通し、似たパスや他の API は通さない", () => {
    expect(middleware(request(undefined, "/api/healthcheck")).headers.get("x-middleware-next")).toBe("1");
    for (const path of ["/api/healthcheck/x", "/api/admin/models", "/api/download"]) {
      expect(middleware(request(undefined, path)).status).toBe(401);
    }
  });

  it.each([
    ["BASIC_AUTH_USERNAME", ""],
    ["BASIC_AUTH_PASSWORD", ""],
    ["BASIC_AUTH_USERNAME", undefined],
    ["BASIC_AUTH_PASSWORD", undefined],
  ])("%s が %p なら素通しする", (name, value) => {
    if (value === undefined) delete process.env[name];
    else process.env[name] = value;
    expect(middleware(request()).headers.get("x-middleware-next")).toBe("1");
  });
});
