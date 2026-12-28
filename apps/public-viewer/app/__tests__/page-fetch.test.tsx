/**
 * @jest-environment node
 */
import type { ReactElement } from "react";

jest.mock("@/components/ApiConnectionError", () => ({ ApiConnectionError: () => null }));
jest.mock("@/components/Footer", () => ({ Footer: () => null }));
jest.mock("@/components/Header", () => ({ Header: () => null }));
jest.mock("@/components/ShellFooter", () => ({ ShellFooter: () => null }));
jest.mock("../faq/Contact", () => ({ Contact: () => null }));
jest.mock("../faq/Faq", () => ({ Faq: () => null }));
jest.mock("@/components/report/ReportListShell", () => ({ ReportListShell: () => null }));
jest.mock("@/components/report/ReportListView", () => ({ ReportListView: () => null }));
jest.mock("@/components/report/ReportShell", () => ({ ReportShell: () => null }));
jest.mock("@/components/report/ReportView", () => ({ ReportView: () => null }));
jest.mock("@/components/reporter/Reporter", () => ({ Reporter: () => null }));
jest.mock("next/server", () => ({ connection: jest.fn(async () => {}) }));

import { ApiConnectionError } from "@/components/ApiConnectionError";
import { Footer } from "@/components/Footer";
import { ShellFooter } from "@/components/ShellFooter";
import { ReportListShell } from "@/components/report/ReportListShell";
import { ReportListView } from "@/components/report/ReportListView";
import { ReportShell } from "@/components/report/ReportShell";
import { ReportView } from "@/components/report/ReportView";
import { connection } from "next/server";
import ReportPage, { generateMetadata as reportMetadata, generateStaticParams } from "../[slug]/page";
import FaqPage from "../faq/page";
import ListPage, { generateMetadata as listMetadata } from "../page";
import { SHELL_SLUG } from "../utils/static-build";

const API = "http://api:8000";
const meta = { reporter: "発行者", message: "ごあいさつ", isDefault: false };
const reports = [
  { slug: "park", title: "A", status: "ready" },
  { slug: "road", title: "B", status: "processing" },
  { slug: "tram", title: "C", status: "ready" },
];
const report = { config: { question: "問い" }, overview: "レポートの概要", visibility: "public" };

let failReportsWith: number | undefined;
let failMetaWith: number | undefined;
/** 本物の API と同じく、公開 API キーの無い要求は 401、知らないパスは 404 にする */
const api = jest.fn(async (input: string, init?: RequestInit & { next?: { tags: string[] } }) => {
  if (input === `${API}/meta/metadata.json`) {
    return failMetaWith ? Response.json({ detail: "error" }, { status: failMetaWith }) : Response.json(meta);
  }
  if (new Headers(init?.headers).get("x-api-key") !== "public-key") {
    return Response.json({ detail: "Invalid API key" }, { status: 401 });
  }
  if (failReportsWith) return Response.json({ detail: "error" }, { status: failReportsWith });
  if (input === `${API}/reports`) return Response.json(reports);
  if (input === `${API}/reports/park`) return Response.json(report);
  return Response.json({ detail: "Not found" }, { status: 404 });
});

const originalEnv = process.env;
const originalFetch = global.fetch;

function setMode(mode: "ssr" | "export" | "shell", extra: Record<string, string> = {}) {
  Object.assign(process.env, extra);
  if (mode !== "ssr") process.env.NEXT_PUBLIC_OUTPUT_MODE = "export";
  if (mode === "shell") process.env.NEXT_PUBLIC_STATIC_SHELL = "1";
}

beforeEach(() => {
  process.env = {
    ...originalEnv,
    API_BASEPATH: API,
    NEXT_PUBLIC_PUBLIC_API_KEY: "public-key",
    NEXT_PUBLIC_SITE_URL: "https://example.org",
  };
  for (const key of ["NEXT_PUBLIC_OUTPUT_MODE", "NEXT_PUBLIC_STATIC_SHELL", "BUILD_SLUGS"]) {
    Reflect.deleteProperty(process.env, key);
  }
  failReportsWith = undefined;
  failMetaWith = undefined;
  api.mockClear();
  (connection as jest.Mock).mockClear();
  global.fetch = api as unknown as typeof fetch;
});

afterEach(() => {
  process.env = originalEnv;
  global.fetch = originalFetch;
});

const paramsOf = (slug: string) => ({ params: Promise.resolve({ slug }) });
const tagsByUrl = () => Object.fromEntries(api.mock.calls.map(([url, init]) => [url, init?.next?.tags]));

describe("レポート詳細のページ", () => {
  // タグが無い・違うと、管理画面で非公開にしたり編集したりしても、公開側のキャッシュが失効しない
  const expectedTags = { [`${API}/meta/metadata.json`]: ["meta"], [`${API}/reports/park`]: ["report-park"] };

  it("公開 API キーを付けて読んだレポートを、失効用のタグつきで描画する", async () => {
    setMode("ssr");
    const page = (await ReportPage(paramsOf("park"))) as ReactElement<{ result: unknown; meta: unknown }>;
    expect(page.type).toBe(ReportView);
    expect(page.props).toMatchObject({ result: report, meta });
    expect(tagsByUrl()).toEqual(expectedTags);
  });

  it("metadata も同じキーとタグで読み、レポート別の共有画像を共通画像で上書きしない", async () => {
    setMode("ssr");
    const metadata = await reportMetadata(paramsOf("park"));
    expect(metadata).toMatchObject({ title: "問い - 発行者", description: "レポートの概要" });
    expect(metadata.openGraph).toBeUndefined();
    expect(tagsByUrl()).toEqual(expectedTags);
  });

  it("shell ビルドでは API を読まず、実行時に読む画面を返す", async () => {
    setMode("shell");
    const page = (await ReportPage(paramsOf(SHELL_SLUG))) as ReactElement;
    expect(page.type).toBe(ReportShell);
    expect(await reportMetadata(paramsOf(SHELL_SLUG))).toEqual({});
    expect(api).not.toHaveBeenCalled();
  });
});

describe("書き出すレポートの一覧（generateStaticParams）", () => {
  it("静的書き出しでは、API の一覧のうち公開状態のものだけを書き出す", async () => {
    setMode("export");
    expect(await generateStaticParams()).toEqual([{ slug: "park" }, { slug: "tram" }]);
  });

  it("サーバーモードでは、ビルド時に API を読まない", async () => {
    setMode("ssr");
    expect(await generateStaticParams()).toEqual([]);
    expect(api).not.toHaveBeenCalled();
  });

  it("shell ビルドでは、API を読まずに共通の 1 ルートだけを書き出す", async () => {
    setMode("shell");
    expect(await generateStaticParams()).toEqual([{ slug: SHELL_SLUG }]);
    expect(api).not.toHaveBeenCalled();
  });

  it("API が失敗したら、レポートの無いまま書き出さず、原因つきでビルドを止める", async () => {
    setMode("export");
    failReportsWith = 503;
    await expect(generateStaticParams()).rejects.toThrow(/一覧の取得に失敗.*503/);
  });
});

describe("レポート一覧のページ", () => {
  type ListProps = { reports: { slug: string }[]; meta: unknown };

  it("サーバーモードでは、要求のたびに公開 API キーを付けて読んだ一覧を描画する", async () => {
    setMode("ssr");
    const page = (await ListPage()) as ReactElement<ListProps>;
    expect(page.type).toBe(ReportListView);
    expect(page.props).toMatchObject({ reports, meta });
    // connection() を待たないと、ビルド時の内容が焼き込まれる
    expect(connection).toHaveBeenCalled();
  });

  it("静的書き出しでは connection() を呼ばず、BUILD_SLUGS で選んだレポートだけを一覧に出す", async () => {
    setMode("export", { BUILD_SLUGS: "tram,park" });
    const page = (await ListPage()) as ReactElement<ListProps>;
    expect(page.props.reports.map(({ slug }) => slug)).toEqual(["park", "tram"]);
    expect(connection).not.toHaveBeenCalled();
  });

  it.each([
    ["カンマの後に空白がある", "tram, park"],
    ["空の要素がある", " tram ,, park, "],
  ])("BUILD_SLUGS に%sときも、書き出すページと同じレポートを一覧に出す", async (_name, slugs) => {
    setMode("export", { BUILD_SLUGS: slugs });
    const page = (await ListPage()) as ReactElement<ListProps>;
    expect(page.props.reports.map(({ slug }) => ({ slug }))).toEqual(await generateStaticParams());
    expect(page.props.reports).toHaveLength(2);
  });

  it("題名と説明は metadata.json から作る", async () => {
    setMode("ssr");
    expect(await listMetadata()).toMatchObject({ title: "発行者のレポート一覧 - 広聴AI", description: "ごあいさつ" });
    expect(connection).toHaveBeenCalled();
  });

  it("API に接続できないときは、接続先と原因を示す画面にする", async () => {
    setMode("ssr");
    api.mockRejectedValueOnce(new TypeError("fetch failed"));
    const page = (await ListPage()) as ReactElement<{ children: ReactElement }>;
    expect(page.type).toBe("main");
    expect(page.props.children.type).toBe(ApiConnectionError);
    expect(page.props.children.props).toEqual({ apiUrl: API, errorMessage: "fetch failed", isServerSide: true });
  });

  it.each<[string, () => void, string, number]>([
    ["公開 API キーが違う", () => Object.assign(process.env, { NEXT_PUBLIC_PUBLIC_API_KEY: "wrong" }), "/reports", 401],
    [
      "一覧が 500",
      () => {
        failReportsWith = 500;
      },
      "/reports",
      500,
    ],
    [
      "metadata.json が 500",
      () => {
        failMetaWith = 500;
      },
      "/meta/metadata.json",
      500,
    ],
  ])("%sなら、エラーの応答を一覧として描かず、原因を示す画面にする", async (_name, fail, path, status) => {
    setMode("ssr");
    fail();
    const page = (await ListPage()) as ReactElement<{ children: ReactElement<{ errorMessage: string }> }>;
    const error = page.props.children;
    expect(error.type).toBe(ApiConnectionError);
    expect(error.props.errorMessage).toContain(path);
    expect(error.props.errorMessage).toContain(String(status));
  });

  it.each<[string, () => void, RegExp]>([
    [
      "一覧が 503",
      () => {
        failReportsWith = 503;
      },
      /503/,
    ],
    [
      "metadata.json が 500",
      () => {
        failMetaWith = 500;
      },
      /500/,
    ],
    ["接続できない", () => api.mockRejectedValueOnce(new TypeError("fetch failed")), /fetch failed/],
  ])("静的書き出しで%sなら、エラー画面を焼き込まずにビルドを止める", async (_name, fail, cause) => {
    setMode("export");
    fail();
    await expect(ListPage()).rejects.toThrow(cause);
  });

  it("shell ビルドでは API を読まず、実行時に読む画面を返す", async () => {
    setMode("shell");
    expect(((await ListPage()) as ReactElement).type).toBe(ReportListShell);
    expect(await listMetadata()).toEqual({});
    expect(api).not.toHaveBeenCalled();
  });
});

describe("よくあるご質問のページ", () => {
  const footerOf = async () => {
    const page = (await FaqPage()) as ReactElement<{ children: ReactElement<{ meta?: unknown }>[] }>;
    expect(page.type).not.toBe(ApiConnectionError);
    return page.props.children[2];
  };

  it("サーバーモードでは、フッターの情報を失効用のタグつきで API から読む", async () => {
    setMode("ssr");
    const footer = await footerOf();
    expect(footer.type).toBe(Footer);
    expect(footer.props.meta).toEqual(meta);
    expect(tagsByUrl()).toEqual({ [`${API}/meta/metadata.json`]: ["meta"] });
  });

  it("shell ビルドでは API を読まず、エラー画面を焼き込まない", async () => {
    setMode("shell");
    expect((await footerOf()).type).toBe(ShellFooter);
    expect(api).not.toHaveBeenCalled();
  });
});
