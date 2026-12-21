/**
 * @jest-environment node
 */
import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { GET } from "@/app/api/admin/reports/[slug]/config/route";
import { getAdminApiKey } from "@/app/utils/adminApiKey";

// admin のサーバー側（Route Handler / Server Action）が実行時に読む環境変数。
// NEXT_PUBLIC_* と違ってビルド時に埋め込まれないので、デプロイ経路ごとに
// admin コンテナの実行時の環境変数として渡す必要がある。
const SERVER_ONLY_ENV = "ADMIN_API_KEY";

const repoRoot = path.resolve(__dirname, "../../../../..");
const read = (relativePath: string) => readFileSync(path.join(repoRoot, relativePath), "utf8");

// NEXT_PUBLIC_ADMIN_API_KEY= には一致させず、ADMIN_API_KEY= 単体だけを拾う
const assignsServerOnlyEnv = (text: string) => new RegExp(`(^|[^A-Z_])${SERVER_ONLY_ENV}=`, "m").test(text);

const adminAppDir = path.join(repoRoot, "apps/admin/app");
const listSourceFiles = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "__tests__" ? [] : listSourceFiles(full);
    return /\.(ts|tsx)$/.test(entry.name) && !/\.test\.(ts|tsx)$/.test(entry.name) ? [full] : [];
  });
// Windows でも "/" 区切りで比べる
const relative = (file: string) => path.relative(repoRoot, file).split(path.sep).join("/");

// process.env.X / process.env["X"] / const { X } = process.env のどの書き方も拾う
const readsAdminApiKeyEnv = [
  /process\.env\.(NEXT_PUBLIC_)?ADMIN_API_KEY\b/,
  /process\.env\[\s*["'`](NEXT_PUBLIC_)?ADMIN_API_KEY["'`]\s*\]/,
  /\{[^}]*\b(NEXT_PUBLIC_)?ADMIN_API_KEY\b[^}]*\}\s*=\s*process\.env\b/,
];
// "@/app/utils/adminApiKey" も "../utils/adminApiKey" も拾う
const importsAdminApiKey = /from\s+["'][^"']*\/adminApiKey["']/;

describe("管理キーをブラウザに渡さない（#547）", () => {
  const sources = listSourceFiles(adminAppDir).map((file) => ({
    file: relative(file),
    text: readFileSync(file, "utf8"),
  }));

  it("管理キーの環境変数を読むのは getAdminApiKey だけ", () => {
    const readers = sources
      .filter(({ text }) => readsAdminApiKeyEnv.some((pattern) => pattern.test(text)))
      .map(({ file }) => file);
    expect(readers).toEqual(["apps/admin/app/utils/adminApiKey.ts"]);
  });

  it("getAdminApiKey を使うのはサーバー側のコードだけ", () => {
    // Server Action（"use server"）、Route Handler、Server Component のページ、Route Handler 用の中継
    const serverOnlyFiles = new Set(["apps/admin/app/page.tsx", "apps/admin/app/utils/adminApiProxy.ts"]);
    const clientUsers = sources
      .filter(({ text }) => importsAdminApiKey.test(text))
      .filter(
        ({ file, text }) =>
          !text.startsWith('"use server";') && !file.endsWith("/route.ts") && !serverOnlyFiles.has(file),
      )
      .map(({ file }) => file);
    expect(clientUsers).toEqual([]);
  });

  it("検査のパターンが、別の書き方の読み出しと相対パスの import も拾う", () => {
    for (const text of [
      "const key = process.env.ADMIN_API_KEY;",
      'const key = process.env["NEXT_PUBLIC_ADMIN_API_KEY"];',
      "const { ADMIN_API_KEY } = process.env;",
    ]) {
      expect(readsAdminApiKeyEnv.some((pattern) => pattern.test(text))).toBe(true);
    }
    expect(readsAdminApiKeyEnv.some((pattern) => pattern.test("ADMIN_API_KEY is not set"))).toBe(false);
    expect(importsAdminApiKey.test('import { getAdminApiKey } from "../utils/adminApiKey";')).toBe(true);
    expect(importsAdminApiKey.test('import { getAdminApiKey } from "@/app/utils/adminApiKey";')).toBe(true);
  });

  it("ADMIN_API_KEY を正とし、旧名の NEXT_PUBLIC_ADMIN_API_KEY は無いときだけ読む", () => {
    const originalEnv = process.env;
    try {
      process.env = { ...originalEnv, ADMIN_API_KEY: "server", NEXT_PUBLIC_ADMIN_API_KEY: "legacy" };
      expect(getAdminApiKey()).toBe("server");
      const { ADMIN_API_KEY: _omitted, ...rest } = originalEnv;
      process.env = { ...rest, NEXT_PUBLIC_ADMIN_API_KEY: "legacy" };
      expect(getAdminApiKey()).toBe("legacy");
    } finally {
      process.env = originalEnv;
    }
  });
});

describe("admin のサーバー側が読む ADMIN_API_KEY の設定経路", () => {
  it("make azure-config-update が admin コンテナに ADMIN_API_KEY を渡す", () => {
    const makefile = read("Makefile");
    const target = makefile.match(/^azure-config-update:\n([\s\S]*?)(?=\n\S)/m);
    expect(target).not.toBeNull();
    const adminUpdate = target?.[1].match(/az containerapp update --name admin [\s\S]*?(?=&& \\\n\s*echo|"\s*$)/);
    expect(adminUpdate).not.toBeNull();
    expect(adminUpdate?.[0]).toContain(`'${SERVER_ONLY_ENV}=$(${SERVER_ONLY_ENV})'`);
  });

  it("azure-deploy.yml の admin 更新が ADMIN_API_KEY を secret から渡す", () => {
    const workflow = read(".github/workflows/azure-deploy.yml");
    const adminUpdate = workflow.match(/az containerapp update --name admin [\s\S]*?update_pids\+=/);
    expect(adminUpdate).not.toBeNull();
    expect(adminUpdate?.[0]).toContain(`"${SERVER_ONLY_ENV}=secretref:admin-api-key"`);
  });

  it("apps/admin/.env-sample は ADMIN_API_KEY だけを設定し、旧名の NEXT_PUBLIC_ADMIN_API_KEY を案内しない", () => {
    const envSample = read("apps/admin/.env-sample");
    expect(assignsServerOnlyEnv(envSample)).toBe(true);
    expect(envSample).not.toMatch(/^NEXT_PUBLIC_ADMIN_API_KEY=/m);
  });
});

describe("ADMIN_API_KEY が無いときの案内", () => {
  const originalEnv = process.env;

  beforeEach(() => {
    // 管理キーをどちらの名前でも設定していない環境
    const { ADMIN_API_KEY: _omitted, NEXT_PUBLIC_ADMIN_API_KEY: _legacy, ...rest } = originalEnv;
    process.env = { ...rest, API_BASEPATH: "http://api.test" };
  });

  afterEach(() => {
    process.env = originalEnv;
  });

  it("再利用設定の取得は 500 を返し、admin 側に ADMIN_API_KEY を足すよう案内する", async () => {
    const fetchMock = jest.fn();
    global.fetch = fetchMock;

    const response = await GET(new Request("http://admin.test"), { params: Promise.resolve({ slug: "r1" }) });

    expect(response.status).toBe(500);
    const body = await response.json();
    expect(body.detail).toContain("ADMIN_API_KEY is not set");
    expect(body.detail).toContain("admin のサーバー側の環境変数");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
