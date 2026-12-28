import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Meta, Result } from "@/type";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { ReportListShell } from "./ReportListShell";
import { ReportShell } from "./ReportShell";

let pathname = "/";
jest.mock("next/navigation", () => ({ ...jest.requireActual("next/navigation"), usePathname: () => pathname }));
// 本文の描画（グラフなど）は別のテストで見る。ここでは渡されたレポートと作成者の欄だけを出す
jest.mock("./LocalizedReportView", () => ({
  LocalizedReportView: ({ result, reporter }: { result: Result; reporter: ReactNode }) => (
    <main>
      <h1>{result.config.question}</h1>
      {reporter}
    </main>
  ),
}));

const meta: Meta = {
  reporter: "発行者",
  message: "ご協力ありがとうございました",
  webLink: "https://example.org/web",
  privacyLink: "https://example.org/privacy",
  termsLink: "https://example.org/terms",
  isDefault: false,
};
const report = (question: string, visibility = "public") => ({ config: { question }, visibility });

type Reply = { status?: number; body?: unknown; text?: string; error?: Error };
/** 同梱ファイルの置き場。載せていないファイルは 404 になる */
let files: Record<string, Reply | Promise<Reply>> = {};
const fetchMock = jest.fn(async (url: string, _init?: RequestInit) => {
  const { status = 200, body, text, error } = (await files[url]) ?? { status: 404 };
  if (error) throw error;
  return {
    ok: status < 300,
    status,
    statusText: "",
    json: async () => (text === undefined ? body : JSON.parse(text)),
  };
});

const originalEnv = process.env;
const originalFetch = global.fetch;

beforeAll(() => {
  // ヘッダーの画面幅の判定が要求する（jsdom には無い）
  window.matchMedia ??= ((query: string) => ({
    matches: false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })) as unknown as typeof window.matchMedia;
});

beforeEach(() => {
  process.env = {
    ...originalEnv,
    NEXT_PUBLIC_OUTPUT_MODE: "export",
    NEXT_PUBLIC_STATIC_SHELL: "1",
    NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH: "/base",
  };
  fetchMock.mockClear();
  global.fetch = fetchMock as unknown as typeof fetch;
  files = { "/base/data/metadata.json": { body: meta } };
  document.head.innerHTML = '<title>同梱時の題</title><meta name="robots" content="noindex, nofollow">';
});

afterEach(() => {
  process.env = originalEnv;
  global.fetch = originalFetch;
  document.head.innerHTML = "";
});

const robots = () => [...document.head.querySelectorAll<HTMLMetaElement>('meta[name="robots"]')].map((m) => m.content);
const ui = (node: ReactNode) => <Provider>{node}</Provider>;

async function renderShell(node: ReactNode) {
  const view = render(ui(node));
  await act(async () => {});
  return view;
}

describe("ReportShell", () => {
  it("URL の slug のレポートを同梱データから読み、題名と作成者の情報を出す", async () => {
    pathname = "/base/my-report/";
    files["/base/data/reports/my-report.json"] = { body: report("駅前の問い") };
    await renderShell(<ReportShell />);

    expect(screen.getByRole("heading", { name: "駅前の問い" })).toBeInTheDocument();
    expect(document.title).toBe("駅前の問い - 発行者");
    expect(robots()).toEqual(["index, follow"]);
    // 差し替えたレポートが、ブラウザのキャッシュで古いまま出ないようにする
    for (const [, init] of fetchMock.mock.calls) expect(init).toEqual({ cache: "no-store" });

    expect(screen.getByText("ご協力ありがとうございました")).toBeInTheDocument();
    const links = (name: RegExp) =>
      screen.getAllByRole("link", { name }).map((link) => (link as HTMLAnchorElement).getAttribute("href"));
    expect(links(/ウェブページ/)).toEqual(["https://example.org/web"]);
    expect(links(/プライバシーポリシー/)).toEqual(["https://example.org/privacy"]);
    // 作成者の欄とフッターの両方に出る
    expect(links(/利用規約/)).toEqual(["https://example.org/terms", "https://example.org/terms"]);
  });

  it("限定公開のレポートは noindex にする（robots の指定がまだ無いときも）", async () => {
    document.head.innerHTML = "";
    pathname = "/base/hidden/";
    files["/base/data/reports/hidden.json"] = { body: report("限定の問い", "unlisted") };
    await renderShell(<ReportShell />);
    expect(screen.getByRole("heading", { name: "限定の問い" })).toBeInTheDocument();
    expect(robots()).toEqual(["noindex, nofollow"]);
  });

  it("読み込み中は、配布時に付けた題名と noindex を書き換えない", async () => {
    pathname = "/base/hidden/";
    files["/base/data/reports/hidden.json"] = new Promise(() => {});
    await renderShell(<ReportShell />);
    expect(document.title).toBe("同梱時の題");
    expect(robots()).toEqual(["noindex, nofollow"]);
  });

  it("作成者名が無いときは、題名を問いだけにする", async () => {
    pathname = "/base/r/";
    files["/base/data/metadata.json"] = { body: { isDefault: false, reporter: null } };
    files["/base/data/reports/r.json"] = { body: report("問いだけ") };
    await renderShell(<ReportShell />);
    expect(document.title).toBe("問いだけ");
  });

  it("画像が同梱されていなければ、作成者の画像の欄を消す", async () => {
    pathname = "/base/r/";
    files["/base/data/reports/r.json"] = { body: report("問い") };
    await renderShell(<ReportShell />);
    const image = screen.getByRole("img", { name: "発行者" });
    expect(image).toHaveAttribute("src", "/base/meta/reporter.png");
    fireEvent.error(image);
    expect(screen.queryByRole("img", { name: "発行者" })).not.toBeInTheDocument();
  });

  it("レポートが無ければ「見つからない」とトップへのリンクを出し、noindex にする", async () => {
    document.head.innerHTML = '<meta name="robots" content="index, follow">';
    pathname = "/base/missing/";
    await renderShell(<ReportShell />);
    expect(screen.getByText("ページが見つかりませんでした")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "トップに戻る" })).toHaveAttribute("href", "/");
    expect(robots()).toEqual(["noindex, nofollow"]);
    expect(document.title).toContain("見つかりませんでした");
  });

  it("URL に slug が無ければ、何も読みに行かず「見つからない」にする", async () => {
    pathname = "/base/";
    await renderShell(<ReportShell />);
    expect(screen.getByText("ページが見つかりませんでした")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  const reportUrl = "/base/data/reports/r.json";
  const metaUrl = "/base/data/metadata.json";
  it.each<[string, string, Reply, RegExp]>([
    ["metadata.json が無い", metaUrl, { status: 404 }, /404/],
    ["metadata.json が 500", metaUrl, { status: 500 }, /500/],
    ["レポートが 500", reportUrl, { status: 500 }, /500/],
    ["レポートの通信に失敗", reportUrl, { error: new TypeError("Failed to fetch") }, /Failed to fetch/],
    ["レポートの JSON が壊れている", reportUrl, { text: "{" }, /JSON として読めませんでした/],
  ])("%s: 「見つからない」と取り違えず、失敗したファイルと理由を示す", async (_, url, reply, reason) => {
    pathname = "/base/r/";
    files[reportUrl] = { body: report("問い") };
    files[url] = reply;
    await renderShell(<ReportShell />);
    expect(screen.getByText(`取得先: ${url}`)).toBeInTheDocument();
    expect(screen.getByText(reason)).toBeInTheDocument();
    expect(screen.queryByText("ページが見つかりませんでした")).not.toBeInTheDocument();
    expect(robots()).toEqual(["noindex, nofollow"]);
  });

  it.each<[string, Reply]>([
    ["届いて", { body: report("古い問い") }],
    ["失敗して", { status: 500 }],
  ])("別のレポートへ移った後に前のレポートが遅れて%sも、表示を上書きしない", async (_, late) => {
    let settle: (reply: Reply) => void = () => {};
    files["/base/data/reports/old.json"] = new Promise((resolve) => {
      settle = resolve;
    });
    files["/base/data/reports/new.json"] = { body: report("新しい問い") };
    pathname = "/base/old/";
    const { rerender } = await renderShell(<ReportShell />);
    pathname = "/base/new/";
    await act(async () => rerender(ui(<ReportShell />)));
    expect(screen.getByRole("heading", { name: "新しい問い" })).toBeInTheDocument();

    await act(async () => settle(late));
    expect(screen.getByRole("heading", { name: "新しい問い" })).toBeInTheDocument();
    expect(document.title).toBe("新しい問い - 発行者");
  });
});

describe("ReportListShell", () => {
  const listUrl = "/base/data/reports.json";
  const metaUrl = "/base/data/metadata.json";

  it("同梱の一覧を、それぞれのレポートへのリンクと日本時間の作成日時つきで出す", async () => {
    files[listUrl] = {
      body: [
        { slug: "a", title: "一つ目", description: "説明A", createdAt: "2026-01-01T15:30:00Z" },
        { slug: "b", title: "二つ目", description: "" },
      ],
    };
    await renderShell(<ReportListShell />);
    const first = screen.getByRole("link", { name: /一つ目/ });
    expect(first.getAttribute("href")).toMatch(/^\/a\/?$/);
    expect(first).toHaveTextContent("説明A");
    expect(first).toHaveTextContent("2026/1/2 0:30:00");
    const second = screen.getByRole("link", { name: /二つ目/ });
    expect(second.getAttribute("href")).toMatch(/^\/b\/?$/);
    expect(second).not.toHaveTextContent("作成日時");
    expect(screen.queryByText("レポートが0件です")).not.toBeInTheDocument();
    expect(screen.getByText("発行者")).toBeInTheDocument();
    expect(robots()).toEqual(["index, follow"]);
  });

  it("一覧が空なら、エラーでなく 0 件の案内を出す", async () => {
    files[listUrl] = { body: [] };
    await renderShell(<ReportListShell />);
    expect(screen.getByText("レポートが0件です")).toBeInTheDocument();
  });

  it.each<[string, string, Reply, RegExp]>([
    ["一覧が無い", listUrl, { status: 404 }, /404/],
    ["metadata.json が無い", metaUrl, { status: 404 }, /404/],
    ["metadata.json が 500", metaUrl, { status: 500 }, /500/],
    ["一覧の JSON が壊れている", listUrl, { text: "[" }, /JSON として読めませんでした/],
  ])("%s: 0 件と取り違えず、失敗したファイルと理由を示す", async (_, url, reply, reason) => {
    files[listUrl] = { body: [] };
    files[url] = reply;
    await renderShell(<ReportListShell />);
    expect(screen.getByText(`取得先: ${url}`)).toBeInTheDocument();
    expect(screen.getByText(reason)).toBeInTheDocument();
    expect(screen.queryByText("レポートが0件です")).not.toBeInTheDocument();
  });
});

describe("本文の範囲を示す main が、どの状態でも 1 つだけある", () => {
  const listUrl = "/base/data/reports.json";
  const reportUrl = "/base/data/reports/r.json";
  const pending = new Promise<Reply>(() => {});
  it.each<[string, ReactNode, string, Reply | Promise<Reply>]>([
    ["レポート：表示", <ReportShell key="s" />, reportUrl, { body: report("問い") }],
    ["レポート：読み込み中", <ReportShell key="s" />, reportUrl, pending],
    ["レポート：見つからない", <ReportShell key="s" />, reportUrl, { status: 404 }],
    ["レポート：取得の失敗", <ReportShell key="s" />, reportUrl, { status: 500 }],
    ["一覧：表示", <ReportListShell key="s" />, listUrl, { body: [] }],
    ["一覧：読み込み中", <ReportListShell key="s" />, listUrl, pending],
    ["一覧：取得の失敗", <ReportListShell key="s" />, listUrl, { status: 500 }],
  ])("%s", async (_, shell, url, reply) => {
    pathname = "/base/r/";
    files[url] = reply;
    await renderShell(shell);
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });
});
