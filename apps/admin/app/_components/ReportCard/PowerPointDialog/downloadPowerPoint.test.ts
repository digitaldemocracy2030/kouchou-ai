/**
 * @jest-environment node
 */
import { dirname } from "node:path";
import { downloadPowerPoint } from "./downloadPowerPoint";

const mockHeaders = jest.fn();
jest.mock("next/headers", () => ({ headers: async () => mockHeaders() }));

// pptx の中身は、書き出しに使われている jszip（pptxgenjs の依存）で読む
const JSZip = require(require.resolve("jszip", { paths: [dirname(require.resolve("pptxgenjs"))] }));

// pptxgenjs は Node だと分かると、画像を読むための部品を動的 import で先読みする。jest の中では動的 import が
// 使えず例外になるので先読みさせない（表紙は base64 で渡すため、この部品は使わない）
Object.defineProperty(process, "release", { value: { ...process.release, name: "jest" } });

const originalEnv = process.env;
const fetchSpy = jest.spyOn(global, "fetch");
const PNG = `data:image/png;base64,${Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]).toString("base64")}`;
const cover = { data: PNG, width: 400, height: 300 };

const report = {
  arguments: [
    { argument: " バスを増やす ", cluster_ids: ["0", "1_0", "2_0"] },
    { argument: "  ", cluster_ids: ["0", "1_0"] },
    { argument: "夜間も走らせる", cluster_ids: ["0", "1_0"] },
    { argument: "運賃を下げる", cluster_ids: ["0", "1_0"] },
    { argument: "四つ目の例", cluster_ids: ["0", "1_0"] },
  ],
  clusters: [
    { level: 0, id: "0", label: "全体", takeaway: "" },
    { level: 1, id: "1_0", label: "交通の話題", takeaway: "移動手段の要約" },
    { level: 1, id: "1_1", label: "意見のない話題", takeaway: "" },
    { level: 2, id: "2_0", label: "下位の話題", takeaway: "" },
  ],
  config: { name: "input-file", question: "まちに何が必要か" },
  overview: "全体の概要文",
  comment_num: 1234,
  comments: { "1": { comment: "元コメントの全文" } },
};

/** スライドごとの文字とリンク先 */
async function readSlides(result: Awaited<ReturnType<typeof downloadPowerPoint>>) {
  if (!result.ok) throw new Error(result.error);
  const zip = await JSZip.loadAsync(Buffer.from(result.data, "base64"));
  const count = Object.keys(zip.files).filter((name) => /^ppt\/slides\/slide\d+\.xml$/.test(name)).length;
  const slides: { text: string; links: string[] }[] = [];
  for (let i = 1; i <= count; i++) {
    const xml: string = await zip.file(`ppt/slides/slide${i}.xml`).async("string");
    const rels: string = await zip.file(`ppt/slides/_rels/slide${i}.xml.rels`).async("string");
    slides.push({
      text: [...xml.matchAll(/<a:t>([^<]*)<\/a:t>/g)].map((match) => match[1]).join("\n"),
      links: [...rels.matchAll(/Target="(https?:[^"]*)"[^>]*TargetMode="External"/g)].map((match) => match[1]),
    });
  }
  const media = Object.keys(zip.files).filter((name) => /^ppt\/media\/.+\.(png|jpe?g)$/.test(name));
  return { slides, media };
}

beforeEach(() => {
  fetchSpy.mockReset().mockImplementation(async () => Response.json(report));
  mockHeaders.mockReset().mockReturnValue(new Headers({ origin: "https://admin.test" }));
  process.env = {
    ...originalEnv,
    API_BASEPATH: "http://api.test",
    ADMIN_API_KEY: "admin-key",
    NEXT_PUBLIC_CLIENT_BASEPATH: "https://viewer.test/base",
  };
});
afterEach(() => {
  process.env = originalEnv;
});
afterAll(() => fetchSpy.mockRestore());

it("管理キーで取得した分析結果を、表紙・概要・第1階層の論点ごとのスライドにする", async () => {
  const result = await downloadPowerPoint("a/b", true);
  const [url, init] = fetchSpy.mock.calls[0];
  expect(url).toBe("http://api.test/admin/reports/a%2Fb/json");
  expect(new Headers(init?.headers).get("x-api-key")).toBe("admin-key");

  const { slides, media } = await readSlides(result);
  expect(slides).toHaveLength(4);
  const [opening, overview, traffic, empty] = slides.map((slide) => slide.text);
  expect(opening).toContain("まちに何が必要か");
  expect(opening).toContain("入力コメント 1,234件");
  expect(opening).toContain("抽出意見 5件");
  expect(overview).toContain("全体の概要文");
  expect(traffic).toContain("交通の話題");
  expect(traffic).toContain("移動手段の要約");
  // 空の意見は例に使わず、例は 3 件まで
  for (const example of ["バスを増やす", "夜間も走らせる", "運賃を下げる"]) expect(traffic).toContain(example);
  expect(traffic).not.toContain("四つ目の例");
  expect(empty).toContain("意見のない話題");
  expect(empty).toContain("抽出意見 0件");
  expect(empty).not.toContain("抽出意見の例");
  const all = slides.map((slide) => slide.text).join("\n");
  expect(all).not.toContain("下位の話題");
  expect(all).not.toContain("元コメントの全文");
  expect(media).toHaveLength(0);
});

it("リンクは、公開ビューアの該当レポートと該当の論点を指す", async () => {
  const result = await downloadPowerPoint("demo", true);
  expect(result).toMatchObject({ ok: true, filename: "kouchou_demo.pptx" });
  const { slides } = await readSlides(result);
  expect(slides.map((slide) => slide.links)).toEqual([
    ["https://viewer.test/base/demo"],
    ["https://viewer.test/base/demo"],
    ["https://viewer.test/base/demo?topic=1_0#report-topic"],
    ["https://viewer.test/base/demo?topic=1_1#report-topic"],
  ]);
});

it("ビューアの場所が相対パスなら、開いている管理画面の origin で補う", async () => {
  process.env.NEXT_PUBLIC_CLIENT_BASEPATH = "/viewer";
  const { slides } = await readSlides(await downloadPowerPoint("demo", true));
  expect(slides[0].links).toEqual(["https://admin.test/viewer/demo"]);
});

it("公開していないレポートや、ビューアの場所が未設定のときは、URL を資料に載せない", async () => {
  const unlisted = await readSlides(await downloadPowerPoint("demo", false));
  expect(unlisted.slides.flatMap((slide) => slide.links)).toEqual([]);
  process.env.NEXT_PUBLIC_CLIENT_BASEPATH = "";
  const noViewer = await readSlides(await downloadPowerPoint("demo", true));
  expect(noViewer.slides.flatMap((slide) => slide.links)).toEqual([]);
});

it("問いも概要もない結果では、中身のない概要スライドを作らない", async () => {
  fetchSpy.mockResolvedValue(
    Response.json({ ...report, overview: "", config: { name: "input-file", question: "" }, comment_num: undefined }),
  );
  const { slides } = await readSlides(await downloadPowerPoint("demo", true));
  expect(slides).toHaveLength(3);
  expect(slides[0].text).toContain("input-file");
  expect(slides[0].text).not.toContain("入力コメント");
});

it("選んだ表紙画像を資料に入れる", async () => {
  const { media } = await readSlides(await downloadPowerPoint("demo", true, cover));
  expect(media).toHaveLength(1);
});

it.each([
  ["PNG・JPEG 以外の中身", { data: "data:image/svg+xml;base64,PHN2Zz4=" }],
  ["種類を PNG と偽った中身", { data: "data:image/png;base64,PHN2Zz4=" }],
  ["外部の URL", { data: "https://evil.test/cover.png" }],
  ["文字列でない中身", { data: { path: "/etc/passwd" } as unknown as string }],
  ["8 MB を超える画像", { data: PNG + "A".repeat(Math.ceil((8 * 1024 * 1024) / 3) * 4 + 32) }],
  ["幅 0", { width: 0 }],
  ["高さ 0", { height: 0 }],
  ["数でない幅", { width: Number.NaN }],
  ["数でない高さ", { height: Number.POSITIVE_INFINITY }],
])("表紙が%sなら、分析結果を取りに行かずに断る", async (_name, override) => {
  const result = await downloadPowerPoint("demo", true, { ...cover, ...override });
  expect(result).toEqual({ ok: false, error: expect.stringContaining("表紙画像") });
  expect(fetchSpy).not.toHaveBeenCalled();
});

it("api の失敗・壊れた結果・通信の失敗では、資料を返さず失敗を返す", async () => {
  fetchSpy.mockResolvedValueOnce(Response.json(report, { status: 404 }));
  expect(await downloadPowerPoint("demo", true)).toEqual({ ok: false, error: expect.stringContaining("取得") });
  fetchSpy.mockResolvedValueOnce(Response.json({}));
  expect(await downloadPowerPoint("demo", true)).toEqual({ ok: false, error: expect.stringContaining("書き出せ") });
  fetchSpy.mockRejectedValueOnce(new TypeError("fetch failed"));
  expect(await downloadPowerPoint("demo", true)).toEqual({ ok: false, error: expect.stringContaining("書き出せ") });
});

it.each([["ADMIN_API_KEY"], ["API_BASEPATH"]])("%s が無ければ、api を呼ばずに断る", async (name) => {
  process.env.NEXT_PUBLIC_ADMIN_API_KEY = "";
  process.env.NEXT_PUBLIC_API_BASEPATH = "";
  process.env[name] = "";
  expect(await downloadPowerPoint("demo", true)).toEqual({ ok: false, error: "管理 API が設定されていません。" });
  expect(fetchSpy).not.toHaveBeenCalled();
});
