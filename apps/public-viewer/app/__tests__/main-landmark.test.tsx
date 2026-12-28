import "@testing-library/jest-dom";
import { LocalFileNotice } from "@/components/report/LocalFileNotice";
import { LocalizedReportView } from "@/components/report/LocalizedReportView";
import { Provider } from "@/components/ui/provider";
import type { Result } from "@/type";
import { render, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import ErrorPage from "../[slug]/error";
import NotFound from "../[slug]/not-found";
import FaqPage from "../faq/page";
import ListPage from "../page";

jest.mock("next/server", () => ({ connection: async () => {} }));
// 画像の有無をサーバー側で確かめる async の部品なので、jsdom では描画できない
jest.mock("@/components/reporter/Reporter", () => ({ Reporter: () => null }));
// グラフの描画は別のテストで見る
jest.mock("@/components/report/ClientContainer", () => ({ ClientContainer: () => null }));
jest.mock("@/components/report/ReportExploration", () => ({ ReportExploration: () => null }));
jest.mock("@/components/report/Analysis", () => ({ Analysis: () => null }));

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
  jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  global.fetch = originalFetch;
  jest.restoreAllMocks();
});

const serveApi = () => {
  global.fetch = (async (url: string) => ({
    ok: true,
    json: async () => (url.endsWith("/reports") ? [] : { reporter: "発行者", isDefault: false }),
  })) as unknown as typeof fetch;
};
const failApi = () => {
  global.fetch = (async () => {
    throw new TypeError("fetch failed");
  }) as unknown as typeof fetch;
};
const result = { config: { question: "問い" }, overview: "概要", arguments: [], clusters: [] } as unknown as Result;

describe("本文の範囲を示す main が 1 ページに 1 つだけある", () => {
  it.each<[string, () => Promise<ReactElement> | ReactElement, string]>([
    [
      "レポート一覧",
      () => {
        serveApi();
        return ListPage();
      },
      "レポート一覧",
    ],
    [
      "レポート一覧の接続エラー",
      () => {
        failApi();
        return ListPage();
      },
      "API接続エラー",
    ],
    [
      "よくあるご質問",
      () => {
        serveApi();
        return FaqPage();
      },
      "お問い合わせ",
    ],
    [
      "よくあるご質問の接続エラー",
      () => {
        failApi();
        return FaqPage();
      },
      "API接続エラー",
    ],
    ["レポート", () => <LocalizedReportView result={result} reporter="発行者の欄" />, "発行者の欄"],
    ["レポートの取得の失敗", () => <ErrorPage error={new Error("x")} reset={() => {}} />, "リトライする"],
    ["レポートが無い", () => <NotFound />, "ページが見つかりませんでした"],
  ])("%s", async (_name, page, content) => {
    render(
      <>
        <Provider>{await page()}</Provider>
        <LocalFileNotice />
      </>,
    );
    // getByRole は 2 つ以上あると失敗する
    const main = screen.getByRole("main");
    expect(within(main).getByText(content)).toBeInTheDocument();
    expect(within(main).queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("ファイルを直接開いたときは、代わりに出す案内が main になる", () => {
    render(<LocalFileNotice />);
    expect(screen.queryByRole("main")).not.toBeInTheDocument();
    const notice = document.getElementById("local-file-notice") as HTMLElement;
    notice.hidden = false;
    expect(screen.getByRole("main")).toBe(notice);
  });
});
