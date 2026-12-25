/**
 * @jest-environment node
 */
import type { NextConfig } from "next";

const ORIGINAL_ENV = process.env;

function loadConfig(env: Record<string, string | undefined>): NextConfig {
  process.env = { ...ORIGINAL_ENV, ...env };
  let config: NextConfig | undefined;
  jest.isolateModules(() => {
    config = require("../../../next.config").default;
  });
  if (!config) throw new Error("next.config not loaded");
  return config;
}

afterEach(() => {
  process.env = ORIGINAL_ENV;
});

describe("next.config rewrites", () => {
  it("サーバーモードでは /meta/* を API に転送する（public/meta をコピーしないため）", async () => {
    const config = loadConfig({
      NEXT_PUBLIC_OUTPUT_MODE: undefined,
      API_BASEPATH: "http://api:8000/",
      NEXT_PUBLIC_API_BASEPATH: "http://localhost:8000",
    });
    expect(config.rewrites).toBeDefined();
    const rewrites = await config.rewrites?.();
    expect(rewrites).toEqual([{ source: "/meta/:path*", destination: "http://api:8000/meta/:path*" }]);
  });

  it("静的書き出しでは copy-image が public/meta に置くので転送しない", async () => {
    const config = loadConfig({ NEXT_PUBLIC_OUTPUT_MODE: "export", API_BASEPATH: "http://api:8000" });
    const rewrites = config.rewrites ? await config.rewrites() : [];
    expect(rewrites).toEqual([]);
  });

  it("API の接続先が未設定なら、行き先の無い転送を作らない", async () => {
    const config = loadConfig({ NEXT_PUBLIC_OUTPUT_MODE: "", API_BASEPATH: "", NEXT_PUBLIC_API_BASEPATH: "" });
    expect(await config.rewrites?.()).toEqual([]);
  });
});

describe("next.config headers", () => {
  /** 全ページに付く CSP を、ディレクティブごとの許可先に分ける */
  async function loadCsp(env: Record<string, string | undefined>) {
    const headers = (await loadConfig({ NEXT_PUBLIC_OUTPUT_MODE: "", ...env }).headers?.()) ?? [];
    const csp = headers
      .find(({ source }) => source === "/:path*")
      ?.headers.find(({ key }) => key === "Content-Security-Policy");
    return Object.fromEntries(
      (csp?.value ?? "").split("; ").map((directive) => {
        const [name, ...values] = directive.split(" ");
        return [name, values];
      }),
    );
  }

  it("サーバーモードでは全ページに CSP を付け、API への接続と散布図の描画だけを追加で許す", async () => {
    const csp = await loadCsp({
      API_BASEPATH: "http://api:8000",
      NEXT_PUBLIC_API_BASEPATH: "https://api.example.org/v1",
      NEXT_PUBLIC_SITE_URL: "https://example.org",
      NEXT_PUBLIC_GA_MEASUREMENT_ID: "",
      NODE_ENV: "production",
    });
    expect(csp["connect-src"]).toEqual(["'self'", "http://api:8000", "https://api.example.org", "https://example.org"]);
    expect(csp["frame-ancestors"]).toEqual(["'self'"]);
    // Plotly の WebGL 散布図は eval を使うので、本番でも許す必要がある
    expect(csp["script-src"]).toEqual(["'self'", "'unsafe-inline'", "'unsafe-eval'"]);
  });

  it("Google Analytics の送信先は、測定 ID を設定したときだけ許す", async () => {
    const csp = await loadCsp({ NEXT_PUBLIC_GA_MEASUREMENT_ID: "G-TEST" });
    expect(csp["script-src"]).toContain("https://www.googletagmanager.com");
    expect(csp["connect-src"]).toContain("https://www.google-analytics.com");
  });

  it("静的書き出しでは付けない（サーバーが無く、Next が警告する）", async () => {
    const config = loadConfig({ NEXT_PUBLIC_OUTPUT_MODE: "export" });
    expect(config.headers ? await config.headers() : []).toEqual([]);
  });
});

describe("next.config の静的書き出しの設定", () => {
  const env = { NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH: "/kouchou", STATIC_EXPORT_DIST_DIR: "dist-static" };

  it("静的書き出しでは、指定したベースパスと出力先を使う", () => {
    expect(loadConfig({ ...env, NEXT_PUBLIC_OUTPUT_MODE: "export" })).toMatchObject({
      output: "export",
      basePath: "/kouchou",
      assetPrefix: "/kouchou",
      distDir: "dist-static",
      trailingSlash: true,
    });
  });

  it("指定が無ければ、サイトの直下向けに既定の出力先へ書き出す", () => {
    const config = loadConfig({
      NEXT_PUBLIC_OUTPUT_MODE: "export",
      NEXT_PUBLIC_STATIC_EXPORT_BASE_PATH: "",
      STATIC_EXPORT_DIST_DIR: "",
    });
    expect(config).toMatchObject({ basePath: "", assetPrefix: "", distDir: ".next" });
  });

  it("サーバーモードでは、静的書き出し用の指定が残っていても使わない", () => {
    const config = loadConfig({ ...env, NEXT_PUBLIC_OUTPUT_MODE: "" });
    expect(config).toMatchObject({ basePath: "", assetPrefix: "", distDir: ".next" });
    expect(config.output).toBeUndefined();
  });
});
