/**
 * @jest-environment node
 */
import { ReportVisibility } from "@/type";

jest.mock("@/components/report/ReportShell", () => ({ ReportShell: () => null }));
jest.mock("@/components/report/ReportView", () => ({ ReportView: () => null }));
jest.mock("@/components/reporter/Reporter", () => ({ Reporter: () => null }));
jest.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

import Page, { generateMetadata } from "../page";

const meta = { reporter: "テスト報告者" };

const makeResult = (visibility: ReportVisibility) => ({
  config: { question: "テストの問い" },
  overview: "概要",
  visibility,
});

const jsonResponse = (body: unknown, status = 200) =>
  ({ ok: status >= 200 && status < 300, status, json: async () => body }) as Response;

const mockFetch = (result: unknown, resultStatus = 200) => {
  global.fetch = jest.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/meta/metadata.json")) {
      return jsonResponse(meta);
    }
    return jsonResponse(result, resultStatus);
  }) as typeof fetch;
};

const params = Promise.resolve({ slug: "test-slug" });

describe("[slug] page (SSR / ISR)", () => {
  const originalEnv = { ...process.env };
  const originalFetch = global.fetch;

  beforeEach(() => {
    process.env = { ...originalEnv, API_BASEPATH: "http://api:8000" };
    process.env.NEXT_PUBLIC_OUTPUT_MODE = undefined;
    process.env.NEXT_PUBLIC_STATIC_SHELL = undefined;
  });

  afterEach(() => {
    process.env = originalEnv;
    global.fetch = originalFetch;
  });

  describe("generateMetadata", () => {
    it("限定公開レポートには noindex, nofollow を付ける", async () => {
      mockFetch(makeResult(ReportVisibility.UNLISTED));
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("metadata.json がエラー（500）を返しても、限定公開レポートには noindex, nofollow を付ける", async () => {
      global.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/meta/metadata.json")) {
          return jsonResponse({}, 500);
        }
        return jsonResponse(makeResult(ReportVisibility.UNLISTED));
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("公開レポートには noindex を付けない", async () => {
      mockFetch(makeResult(ReportVisibility.PUBLIC));
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toBeUndefined();
      expect(metadata.title).toBe("テストの問い - テスト報告者");
    });

    it("metadata.json の本文が壊れていても、限定公開レポートには noindex, nofollow を付ける", async () => {
      global.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/meta/metadata.json")) {
          return {
            ok: true,
            status: 200,
            json: async () => {
              throw new SyntaxError("Unexpected token");
            },
          } as unknown as Response;
        }
        return jsonResponse(makeResult(ReportVisibility.UNLISTED));
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.title).toBe("広聴AI");
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("metadata.json が 404 を返しても、限定公開レポートには noindex, nofollow を付ける", async () => {
      global.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/meta/metadata.json")) {
          return jsonResponse({}, 404);
        }
        return jsonResponse(makeResult(ReportVisibility.UNLISTED));
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("metadata.json の取得が接続の失敗で投げても、限定公開レポートには noindex, nofollow を付ける", async () => {
      global.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/meta/metadata.json")) {
          throw new TypeError("fetch failed");
        }
        return jsonResponse(makeResult(ReportVisibility.UNLISTED));
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.title).toBe("広聴AI");
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("NEXT_PUBLIC_SITE_URL が不正でも、限定公開レポートには noindex, nofollow を付ける", async () => {
      process.env.NEXT_PUBLIC_SITE_URL = "not a url";
      mockFetch(makeResult(ReportVisibility.UNLISTED));
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("NEXT_PUBLIC_SITE_URL が不正なとき、公開レポートはこれまでどおり既定のタイトルだけを返す", async () => {
      process.env.NEXT_PUBLIC_SITE_URL = "not a url";
      mockFetch(makeResult(ReportVisibility.PUBLIC));
      const metadata = await generateMetadata({ params });
      expect(metadata).toEqual({ title: "広聴AI" });
    });

    it("レポートの config が欠けていても、限定公開レポートには noindex, nofollow を付ける", async () => {
      mockFetch({ overview: "概要", visibility: ReportVisibility.UNLISTED });
      const metadata = await generateMetadata({ params });
      expect(metadata.robots).toEqual({ index: false, follow: false });
    });

    it("metadata.json の本文が壊れていても、公開レポートには noindex を付けない", async () => {
      global.fetch = jest.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/meta/metadata.json")) {
          return {
            ok: true,
            status: 200,
            json: async () => {
              throw new SyntaxError("Unexpected token");
            },
          } as unknown as Response;
        }
        return jsonResponse(makeResult(ReportVisibility.PUBLIC));
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.title).toBe("広聴AI");
      expect(metadata.robots).toBeUndefined();
    });

    it("API に届かない場合は既定のタイトルにフォールバックする", async () => {
      global.fetch = jest.fn(async () => {
        throw new TypeError("fetch failed");
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(metadata.title).toBe("広聴AI");
      expect(metadata.robots).toBeUndefined();
    });

    it("SSR でも metadataBase を公開先の URL にする（og:image が localhost を指さない）", async () => {
      process.env.NEXT_PUBLIC_SITE_URL = "https://example.org";
      mockFetch(makeResult(ReportVisibility.PUBLIC));
      const metadata = await generateMetadata({ params });
      expect(String(metadata.metadataBase)).toBe("https://example.org/");
    });

    it("API に届かない場合の既定値でも metadataBase を公開先の URL にする", async () => {
      process.env.NEXT_PUBLIC_SITE_URL = "https://example.org";
      global.fetch = jest.fn(async () => {
        throw new TypeError("fetch failed");
      }) as typeof fetch;
      const metadata = await generateMetadata({ params });
      expect(String(metadata.metadataBase)).toBe("https://example.org/");
    });
  });

  describe("Page", () => {
    it("API 接続エラーを正常な描画として返さず throw する（ISR に失敗結果をキャッシュさせない）", async () => {
      global.fetch = jest.fn(async () => {
        throw new TypeError("fetch failed");
      }) as typeof fetch;
      await expect(Page({ params })).rejects.toThrow();
    });

    it("API が 404 以外のエラーを返した場合も、描画せずに throw する", async () => {
      mockFetch({ detail: "Internal server error" }, 500);
      await expect(Page({ params })).rejects.toThrow("result=500");
    });

    it("API が 404 を返した場合は notFound にする", async () => {
      mockFetch({ detail: "Not found" }, 404);
      await expect(Page({ params })).rejects.toThrow("NEXT_NOT_FOUND");
    });
  });
});
