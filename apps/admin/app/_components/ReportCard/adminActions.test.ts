/**
 * @jest-environment node
 */
import type { ReportDisplayConfig } from "@/type";
import { fetchClusters, updateCluster } from "./ClusterEditDialog/actions";
import { duplicateReport } from "./DuplicateReportDialog/actions";
import { generatePonchie } from "./PonchieDialog/generatePonchie";
import { updateReportConfig } from "./ReportEditDialog/actions";
import { fetchVisualizationConfig, updateVisualizationConfig } from "./VisualizationConfigDialog/actions";

// レポートカードの各ダイアログが呼ぶ Server Action が、api に送る要求と、失敗の返し方を確かめる
const originalEnv = process.env;
const fetchSpy = jest.spyOn(global, "fetch");

beforeEach(() => {
  fetchSpy.mockReset();
  process.env = { ...originalEnv, API_BASEPATH: "http://api.test", ADMIN_API_KEY: "admin-key" };
});
afterEach(() => {
  process.env = originalEnv;
});
afterAll(() => fetchSpy.mockRestore());

function form(values: Record<string, string>) {
  const data = new FormData();
  for (const [name, value] of Object.entries(values)) data.set(name, value);
  return data;
}

/** 直前に送った要求。ヘッダー名の大文字小文字や本文の空白には依存しない */
function sent() {
  expect(fetchSpy).toHaveBeenCalledTimes(1);
  const [url, init] = fetchSpy.mock.calls[0];
  const headers = new Headers(init?.headers);
  return {
    url,
    method: init?.method ?? "GET",
    key: headers.get("x-api-key"),
    contentType: headers.get("content-type"),
    body: init?.body ? JSON.parse(String(init.body)) : undefined,
  };
}

const displayConfig: ReportDisplayConfig = { version: "1", enabledCharts: ["treemap"], defaultChart: "treemap" };
const cluster = { id: "1_2", label: "新しい題名", description: "新しい説明" };

const updates = [
  {
    name: "意見グループの編集",
    run: () => updateCluster("a/b", form(cluster)),
    path: "cluster-label",
    body: cluster,
    invalid: "入力データが不正です: 理由",
  },
  {
    name: "可視化設定の編集",
    run: () => updateVisualizationConfig("a/b", displayConfig),
    path: "visualization-config",
    body: displayConfig,
    invalid: "入力データが不正です: 理由",
  },
  {
    name: "レポート名の編集",
    run: () => updateReportConfig("a/b", form({ question: "新しい問い", intro: "新しい概要" })),
    path: "config",
    body: { question: "新しい問い", intro: "新しい概要" },
    invalid: "理由",
  },
];

describe.each(updates)("$name", ({ run, path, body, invalid }) => {
  it("対象のレポートへ、管理キーと編集した内容を送る", async () => {
    fetchSpy.mockResolvedValue(Response.json({}));
    expect(await run()).toMatchObject({ success: true });
    expect(sent()).toEqual({
      url: `http://api.test/admin/reports/a%2Fb/${path}`,
      method: "PATCH",
      key: "admin-key",
      contentType: "application/json",
      body,
    });
  });

  it("api が断ったら、成功扱いにせず理由を返す", async () => {
    fetchSpy.mockResolvedValue(Response.json({ detail: "理由" }, { status: 400 }));
    expect(await run()).toEqual({ success: false, error: invalid });
  });

  it("理由のない失敗・JSON でない応答・通信の失敗でも、例外にせず失敗を返す", async () => {
    const failure = { success: false, error: expect.stringMatching(/失敗しました$/) };
    fetchSpy.mockResolvedValueOnce(Response.json({}, { status: 500 }));
    expect(await run()).toEqual(failure);
    fetchSpy.mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }));
    expect(await run()).toEqual(failure);
    fetchSpy.mockRejectedValueOnce(new TypeError("fetch failed"));
    expect(await run()).toEqual(failure);
  });
});

it.each([updates[0], updates[1]])("$name は、対象が無いことを入力の誤りと区別する", async ({ run }) => {
  fetchSpy.mockResolvedValue(Response.json({ detail: "Not Found" }, { status: 404 }));
  expect(await run()).toEqual({
    success: false,
    error: expect.stringMatching(/^指定されたレポートの?.*見つかりません$/),
  });
});

it("可視化設定の保存後は、api が保存した設定を返す", async () => {
  fetchSpy.mockResolvedValue(Response.json({ visualizationConfig: displayConfig }));
  expect(await updateVisualizationConfig("demo", displayConfig)).toEqual({ success: true, config: displayConfig });
});

describe.each([
  {
    name: "意見グループの一覧",
    run: () => fetchClusters("a/b"),
    path: "cluster-labels",
    response: { clusters: [cluster] },
    expected: { success: true, clusters: [cluster] },
  },
  {
    name: "可視化設定",
    run: () => fetchVisualizationConfig("a/b"),
    path: "visualization-config",
    response: { visualizationConfig: displayConfig },
    expected: { success: true, config: displayConfig },
  },
])("$name の取得", ({ run, path, response, expected }) => {
  it("管理キーを付けて対象のレポートから読む", async () => {
    fetchSpy.mockResolvedValue(Response.json(response));
    expect(await run()).toEqual(expected);
    expect(sent()).toMatchObject({
      url: `http://api.test/admin/reports/a%2Fb/${path}`,
      method: "GET",
      key: "admin-key",
    });
  });

  it("失敗を「空」や「未設定」と取り違えない", async () => {
    // 本文の形が正しくても、失敗の status なら編集を始めさせない
    fetchSpy.mockResolvedValueOnce(Response.json(response, { status: 500 }));
    expect(await run()).toEqual({ success: false, error: expect.stringContaining("取得に失敗") });
    fetchSpy.mockRejectedValueOnce(new TypeError("fetch failed"));
    expect(await run()).toEqual({ success: false, error: expect.stringContaining("取得に失敗") });
  });
});

describe("ポンチ絵の生成", () => {
  it("管理キーを付けて POST し、画像を base64 で返す", async () => {
    fetchSpy.mockResolvedValue(new Response(new Uint8Array([0x89, 0x50, 0xff])));
    expect(await generatePonchie("a/b")).toEqual({ ok: true, data: "iVD/" });
    expect(sent()).toMatchObject({
      url: "http://api.test/admin/reports/a%2Fb/ponchie",
      method: "POST",
      key: "admin-key",
    });
  });

  it.each([["ADMIN_API_KEY"], ["API_BASEPATH"]])("%s が無ければ、api を呼ばずに断る", async (name) => {
    process.env.NEXT_PUBLIC_ADMIN_API_KEY = "";
    process.env.NEXT_PUBLIC_API_BASEPATH = "";
    process.env[name] = "";
    expect(await generatePonchie("demo")).toEqual({ ok: false, error: "管理 API が設定されていません。" });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("api の理由は伝え、文字列でない detail や JSON でない応答は画面に出さない", async () => {
    fetchSpy.mockResolvedValueOnce(Response.json({ detail: "利用上限です" }, { status: 429 }));
    expect(await generatePonchie("demo")).toEqual({ ok: false, error: "利用上限です" });
    fetchSpy.mockResolvedValueOnce(Response.json({ detail: [{ msg: "x" }] }, { status: 422 }));
    expect(await generatePonchie("demo")).toEqual({ ok: false, error: expect.stringContaining("生成できません") });
    fetchSpy.mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }));
    expect(await generatePonchie("demo")).toEqual({ ok: false, error: expect.stringContaining("生成できません") });
    fetchSpy.mockRejectedValueOnce(new TypeError("fetch failed"));
    expect(await generatePonchie("demo")).toEqual({ ok: false, error: expect.stringContaining("接続できません") });
  });
});

describe("レポートの再利用", () => {
  it("新しい slug と変更した設定を api に送る", async () => {
    fetchSpy.mockResolvedValue(Response.json({ report: { slug: "copied" } }));
    const overrides = { model: "new-model", cluster: [3, 9] };
    const result = await duplicateReport("a/b", { newSlug: "copy", reuseEnabled: false, overrides });
    expect(result).toEqual({ success: true, slug: "copied" });
    expect(sent()).toMatchObject({
      url: "http://api.test/admin/reports/a%2Fb/duplicate",
      body: { newSlug: "copy", reuse: { enabled: false }, overrides },
    });
  });

  it("管理キーが無ければ、api を呼ばずに設定の誤りを知らせる", async () => {
    process.env.ADMIN_API_KEY = "";
    process.env.NEXT_PUBLIC_ADMIN_API_KEY = "";
    await expect(duplicateReport("demo", { reuseEnabled: true })).rejects.toThrow("ADMIN_API_KEY is not set");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("api が断った理由を返し、作られた slug が分からないときも成功扱いにしない", async () => {
    fetchSpy.mockResolvedValueOnce(Response.json({ detail: "slug が重複しています" }, { status: 409 }));
    expect(await duplicateReport("demo", { newSlug: "copy", reuseEnabled: true })).toEqual({
      success: false,
      error: "slug が重複しています",
    });
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    fetchSpy.mockResolvedValueOnce(Response.json({}));
    expect(await duplicateReport("demo", { reuseEnabled: true })).toMatchObject({ success: false });
    warn.mockRestore();
    fetchSpy.mockRejectedValueOnce(new Error("接続できません"));
    expect(await duplicateReport("demo", { reuseEnabled: true })).toEqual({ success: false, error: "接続できません" });
  });
});
