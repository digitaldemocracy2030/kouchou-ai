/**
 * @jest-environment node
 */
import { getPlugins, importPluginData, previewPluginData, validatePluginSource } from "./plugins";
import { listPromptSourceReports } from "./promptSources";
import { deleteSpreadsheetData, getSpreadsheetData, importSpreadsheet } from "./spreadsheet";

let mockAdminKey = "admin-key";
jest.mock("@/app/utils/adminApiKey", () => ({ getAdminApiKey: () => mockAdminKey }));
jest.mock("@/app/utils/api", () => ({
  ...jest.requireActual("@/app/utils/api"),
  getApiBaseUrl: () => "http://api:8000",
}));

const originalFetch = global.fetch;
const mockFetch = jest.fn();

beforeEach(() => {
  mockAdminKey = "admin-key";
  mockFetch.mockReset();
  global.fetch = mockFetch;
  jest.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  global.fetch = originalFetch;
  jest.restoreAllMocks();
});

const respond = (body: unknown, init?: ResponseInit) =>
  mockFetch.mockResolvedValue(new Response(body === null ? null : JSON.stringify(body), init));

/** 送った要求を、キーの有無やパスを確かめやすい形で取り出す */
const sent = () => {
  const [url, init = {}] = mockFetch.mock.calls[0];
  const headers = new Headers(init.headers);
  return {
    url,
    method: init.method ?? "GET",
    adminKey: headers.get("x-api-key"),
    contentType: headers.get("content-type"),
    body: init.body ? JSON.parse(init.body) : undefined,
    cache: init.cache,
  };
};

describe("プラグインの API", () => {
  it("一覧は管理キーを付けてキャッシュせずに取得し、plugins の中身を返す", async () => {
    respond({ plugins: [{ id: "youtube" }] });
    await expect(getPlugins()).resolves.toEqual([{ id: "youtube" }]);
    expect(sent()).toMatchObject({
      url: "http://api:8000/admin/plugins",
      method: "GET",
      adminKey: "admin-key",
      cache: "no-store",
    });
  });

  it.each([
    [
      "validate-source",
      () => validatePluginSource("a/b", "https://example.com/v"),
      { pluginId: "a/b", source: "https://example.com/v" },
    ],
    [
      "preview",
      () => previewPluginData("a/b", "https://example.com/v"),
      { source: "https://example.com/v", limit: 10 },
    ],
    [
      "import",
      () => importPluginData("a/b", "https://example.com/v", "report-1"),
      { source: "https://example.com/v", fileName: "report-1", maxResults: 1000, includeReplies: false },
    ],
  ])("%s は管理キーと入力を JSON で送り、応答をそのまま返す", async (path, call, body) => {
    respond({ success: true });
    await expect(call()).resolves.toEqual({ success: true });
    expect(sent()).toMatchObject({
      url: `http://api:8000/admin/plugins/a%2Fb/${path}`,
      method: "POST",
      adminKey: "admin-key",
      contentType: "application/json",
      body,
    });
  });

  it.each([
    ["一覧", () => getPlugins()],
    ["検証", () => validatePluginSource("youtube", "u")],
    ["プレビュー", () => previewPluginData("youtube", "u")],
    ["取り込み", () => importPluginData("youtube", "u", "report-1")],
  ])("%s が HTTP エラーなら、エラー応答を成功として返さず例外にする", async (_, call) => {
    respond({ detail: "x" }, { status: 502, statusText: "Bad Gateway" });
    await expect(call()).rejects.toThrow("Bad Gateway");
  });
});

describe("スプレッドシートの API", () => {
  it("取り込みは URL とレポート ID を管理キー付きで送る", async () => {
    respond(null);
    await expect(importSpreadsheet("https://docs.google.com/spreadsheets/d/x", "report-1")).resolves.toBeUndefined();
    expect(sent()).toMatchObject({
      url: "http://api:8000/admin/spreadsheet/import",
      method: "POST",
      adminKey: "admin-key",
      contentType: "application/json",
      body: { url: "https://docs.google.com/spreadsheets/d/x", file_name: "report-1" },
    });
  });

  it("取得は ID を URL に埋め込んでキャッシュせずに読み、コメントを返す", async () => {
    respond({ comments: [{ id: "1", comment: "意見" }] });
    await expect(getSpreadsheetData("a/b")).resolves.toEqual({ comments: [{ id: "1", comment: "意見" }] });
    expect(sent()).toMatchObject({
      url: "http://api:8000/admin/spreadsheet/data/a%2Fb",
      method: "GET",
      adminKey: "admin-key",
      cache: "no-store",
    });
  });

  it("削除は対象の入力だけを DELETE する", async () => {
    respond(null);
    await expect(deleteSpreadsheetData("a/b")).resolves.toBeUndefined();
    expect(sent()).toMatchObject({
      url: "http://api:8000/admin/inputs/a%2Fb",
      method: "DELETE",
      adminKey: "admin-key",
    });
  });

  it.each([
    ["401 Unauthorized", "アクセス権限がありません"],
    ["HTTP 401", "アクセス権限がありません"],
    ["404 Client Error", "見つかりません"],
    ["Not Found", "見つかりません"],
    ["comment column is required", "形式が正しくありません"],
    ["必要なカラムがない", "形式が正しくありません"],
    ["その他の失敗", "インポートに失敗しました"],
  ])("取り込みの失敗理由 %s を、直し方が分かる案内に言い換える", async (detail, message) => {
    respond({ detail }, { status: 400 });
    await expect(importSpreadsheet("u", "report-1")).rejects.toThrow(message);
  });

  it.each([
    ["detail が文字列でない応答", () => respond({ detail: [{ msg: "404" }] }, { status: 422 })],
    ["JSON でない応答", () => mockFetch.mockResolvedValue(new Response("<html>", { status: 500 }))],
    ["通信エラー", () => mockFetch.mockRejectedValue(new Error("ECONNREFUSED"))],
  ])("%sでも、取り込みの失敗として伝える", async (_, prepare) => {
    prepare();
    await expect(importSpreadsheet("u", "report-1")).rejects.toThrow("スプレッドシートのインポートに失敗しました");
  });

  it("取得と削除の失敗も、成功扱いにしない", async () => {
    respond({ detail: "x" }, { status: 500 });
    await expect(getSpreadsheetData("report-1")).rejects.toThrow("取得に失敗しました");
    respond({ detail: "x" }, { status: 500 });
    await expect(deleteSpreadsheetData("report-1")).rejects.toThrow("クリアに失敗しました");
  });
});

describe("プロンプトの読み込み元の一覧", () => {
  it("管理キー付きで取得し、選択肢に要る項目だけを返す", async () => {
    respond([{ slug: "a", title: "A", createdAt: "2026-11-01", visibility: "private", tokenUsage: 123 }]);
    await expect(listPromptSourceReports()).resolves.toEqual({
      success: true,
      reports: [{ slug: "a", title: "A", createdAt: "2026-11-01" }],
    });
    expect(sent()).toMatchObject({
      url: "http://api:8000/admin/reports",
      adminKey: "admin-key",
      cache: "no-store",
    });
  });

  it("管理キーが未設定なら、api を呼ばずに設定を案内する", async () => {
    mockAdminKey = "";
    await expect(listPromptSourceReports()).resolves.toEqual({
      success: false,
      error: expect.stringContaining("ADMIN_API_KEY"),
    });
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it.each([
    ["HTTP エラー", () => respond([], { status: 503 }), "503"],
    ["配列でない応答", () => respond({ detail: "x" }), "形式"],
    ["通信エラー", () => mockFetch.mockRejectedValue(new Error("offline")), "取得に失敗"],
  ])("%sを空の一覧として扱わない", async (_, prepare, message) => {
    prepare();
    await expect(listPromptSourceReports()).resolves.toEqual({
      success: false,
      error: expect.stringContaining(message),
    });
  });
});
