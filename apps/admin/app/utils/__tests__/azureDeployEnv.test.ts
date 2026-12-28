/**
 * @jest-environment node
 */
import { spawnSync } from "node:child_process";
import {
  chmodSync,
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

// Azure の Makefile 経路は api と admin を --ingress external で作り、.env の値を設定する。
// .env.example の固定値（ADMIN_API_KEY=admin・REVALIDATE_SECRET=revalidate-secret）や
// 空の BASIC_AUTH_* のまま設定しないことを、make を実際に走らせて確かめる。
// docker は引数を記録するだけの身代わりに差し替え、Azure には一切つながない。
const repoRoot = path.resolve(__dirname, "../../../../..");

// make と sh が無い手元（Windows など）では回せない。CI（ubuntu-latest。ruff-check.yml も make を使う）では必ず回す
const hasMake = spawnSync("make", ["--version"]).status === 0;
const describeWithMake = hasMake || process.env.CI ? describe : describe.skip;

// どの確認にも引っかからない値。各テストは 1 つの値だけを崩し、その確認だけで止まることを見る
const validEnv = {
  ADMIN_API_KEY: "a-random-admin-key-for-test",
  NEXT_PUBLIC_ADMIN_API_KEY: "a-random-admin-key-for-test",
  REVALIDATE_SECRET: "a-random-revalidate-secret-for-test",
  BASIC_AUTH_USERNAME: "operator",
  BASIC_AUTH_PASSWORD: "a-random-password-for-test",
};

// 確認が shell の中で使いうる変数の名前。.env の値がこれを $$ で参照する例に使う。make を走らせる環境からは外し、未設定にしておく
const shellLocalNames = ["u", "p", "v"];

// 値は .env の「KEY=」の後ろにそのまま書く（引用符やコメントもそのまま）。
// 行全体を書き換えたいときは lines に「KEY: 行」を渡す（export 付きの行など）
const runMake = (target: string, overrides: Record<string, string>, lines: Record<string, string> = {}) => {
  const dir = mkdtempSync(path.join(tmpdir(), "azure-deploy-env-"));
  try {
    const bin = path.join(dir, "bin");
    const work = path.join(dir, "work");
    const log = path.join(dir, "docker.log");
    mkdirSync(bin);
    mkdirSync(work);
    writeFileSync(path.join(bin, "docker"), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${log}"\n`);
    chmodSync(path.join(bin, "docker"), 0o755);
    writeFileSync(log, "");

    copyFileSync(path.join(repoRoot, ".env.example"), path.join(work, ".env"));
    let env = readFileSync(path.join(work, ".env"), "utf8");
    for (const [key, value] of Object.entries(overrides)) {
      env = env.replace(new RegExp(`^${key}=.*$`, "m"), () => `${key}=${value}`);
    }
    for (const [key, line] of Object.entries(lines)) {
      env = env.replace(new RegExp(`^${key}=.*$`, "m"), () => line);
    }
    writeFileSync(path.join(work, ".env"), env);
    symlinkSync(path.join(repoRoot, "Makefile"), path.join(work, "Makefile"));

    // azure-setup-all は途中で sleep するので、確認が後ろへずれた場合でも長く待たない
    const makeEnv: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, MAKEFLAGS: "" };
    for (const name of shellLocalNames) delete makeEnv[name];
    const result = spawnSync("make", [target], {
      cwd: work,
      env: makeEnv,
      encoding: "utf8",
      timeout: 20_000,
    });
    return { status: result.status, dockerCalls: readFileSync(log, "utf8") };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
};

// 止まるべき .env（validEnv から 1 つだけ崩す）
const brokenValues: [string, Record<string, string>][] = [
  ["ADMIN_API_KEY が固定値 admin（NEXT_PUBLIC_ADMIN_API_KEY は別の値）", { ADMIN_API_KEY: "admin" }],
  ["ADMIN_API_KEY が空", { ADMIN_API_KEY: "" }],
  ["REVALIDATE_SECRET が固定値 revalidate-secret", { REVALIDATE_SECRET: "revalidate-secret" }],
  ["REVALIDATE_SECRET が空", { REVALIDATE_SECRET: "" }],
  ["BASIC_AUTH_USERNAME だけ空", { BASIC_AUTH_USERNAME: "" }],
  ["BASIC_AUTH_PASSWORD だけ空", { BASIC_AUTH_PASSWORD: "" }],
];

// 書き方のゆれ。確認は、azure-config-update が Azure の環境変数に設定する値と同じ読み方で値を取り出すので、
// どう書いても Azure に渡る値が空・固定値なら止まる
const brokenSpellings: [string, Record<string, string>, Record<string, string>][] = [
  ["一重引用符で囲んだ固定値", { ADMIN_API_KEY: "'admin'" }, {}],
  ["二重引用符で囲んだ固定値", { ADMIN_API_KEY: '"admin"' }, {}],
  ["行末にコメントを付けた固定値", { ADMIN_API_KEY: "admin   # memo" }, {}],
  ["引用符の中に前後の空白がある固定値", { ADMIN_API_KEY: "' admin '" }, {}],
  ["export を付けた固定値", {}, { ADMIN_API_KEY: "export ADMIN_API_KEY=admin" }],
  ["行末が CRLF の固定値", { ADMIN_API_KEY: "admin\r" }, {}],
  ["値の途中に一重引用符がある固定値", { ADMIN_API_KEY: "ad'm'in" }, {}],
  ["値の途中に二重引用符がある固定値", { ADMIN_API_KEY: 'ad"m"in' }, {}],
  ["空の引用符を前に付けた固定値", { ADMIN_API_KEY: "''admin" }, {}],
  ["二重引用符の中で一重引用符に囲んだ固定値", { ADMIN_API_KEY: `"'admin'"` }, {}],
  ["引用符だけの ADMIN_API_KEY", { ADMIN_API_KEY: "''" }, {}],
  ["一重引用符で囲んだ REVALIDATE_SECRET の固定値", { REVALIDATE_SECRET: "'revalidate-secret'" }, {}],
  ["値の途中に一重引用符がある REVALIDATE_SECRET の固定値", { REVALIDATE_SECRET: "revalidate'-'secret" }, {}],
  ["引用符だけの REVALIDATE_SECRET", { REVALIDATE_SECRET: "''" }, {}],
  ["引用符だけの BASIC_AUTH_USERNAME", { BASIC_AUTH_USERNAME: "''" }, {}],
  ["二重引用符だけの BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: '""' }, {}],
  ["コメントだけの BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: "   # memo" }, {}],
  ["引用符で囲んだ空の BASIC_AUTH_PASSWORD と行末のコメント", { BASIC_AUTH_PASSWORD: "''   # memo" }, {}],
  ["行末が CRLF の空の BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: "\r" }, {}],
  ["一重引用符を重ねただけの BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: "''''" }, {}],
  ["二重引用符を重ねただけの BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: '""""' }, {}],
  ["展開すると空になる BASIC_AUTH_PASSWORD", { BASIC_AUTH_PASSWORD: "$$KOUCHOU_TEST_UNSET_VARIABLE" }, {}],
  // 対にならない一重引用符を含む値は、Azure に渡すときに後ろの引数と混ざるので、読めない値として止める
  ["対にならない一重引用符を含む ADMIN_API_KEY", { ADMIN_API_KEY: "a-random-admin-key-for-test'" }, {}],
  // 確認の中で shell の変数に代入しても、後の値の読み取りに見えない（Azure に渡すときの shell にその変数は無い）
  ...shellLocalNames.flatMap((name) =>
    ["BASIC_AUTH_USERNAME", "BASIC_AUTH_PASSWORD", "ADMIN_API_KEY", "REVALIDATE_SECRET"].map(
      (key) =>
        [`未設定の変数 ${name} を参照する ${key}`, { [key]: `$$${name}` }, {}] as [
          string,
          Record<string, string>,
          Record<string, string>,
        ],
    ),
  ),
];

describeWithMake("make azure-config-update の .env の確認", () => {
  it.each([...brokenValues, ["BASIC_AUTH_* が両方空", { BASIC_AUTH_USERNAME: "", BASIC_AUTH_PASSWORD: "" }]] as [
    string,
    Record<string, string>,
  ][])("%s なら、Azure の環境変数を更新しない", (_label, broken) => {
    const { status, dockerCalls } = runMake("azure-config-update", { ...validEnv, ...broken });
    expect(status).not.toBe(0);
    expect(dockerCalls).toBe("");
  });

  it.each(brokenSpellings)("%s でも、Azure の環境変数を更新しない", (_label, broken, lines) => {
    const { status, dockerCalls } = runMake("azure-config-update", { ...validEnv, ...broken }, lines);
    expect(status).not.toBe(0);
    expect(dockerCalls).toBe("");
  });

  it("推測されにくい鍵と Basic 認証を設定していれば、これまでどおり api と admin に設定する", () => {
    const { status, dockerCalls } = runMake("azure-config-update", validEnv);
    expect(status).toBe(0);
    expect(dockerCalls).toContain("az containerapp update --name api");
    expect(dockerCalls).toContain("'ADMIN_API_KEY=a-random-admin-key-for-test'");
    expect(dockerCalls).toContain("'REVALIDATE_SECRET=a-random-revalidate-secret-for-test'");
    expect(dockerCalls).toContain("az containerapp update --name admin");
    expect(dockerCalls).toContain("'BASIC_AUTH_USERNAME=operator'");
    expect(dockerCalls).toContain("'BASIC_AUTH_PASSWORD=a-random-password-for-test'");
  });

  it.each([
    ["一重引用符", { ADMIN_API_KEY: "'a-random-admin-key-for-test'" }, {}],
    ["二重引用符", { ADMIN_API_KEY: '"a-random-admin-key-for-test"' }, {}],
    ["export 付き", {}, { ADMIN_API_KEY: "export ADMIN_API_KEY=a-random-admin-key-for-test" }],
    ["行末が CRLF", { ADMIN_API_KEY: "a-random-admin-key-for-test\r" }, {}],
    ["$ を含む形（展開しても空にならない）", { BASIC_AUTH_PASSWORD: "pa$$word-for-test" }, {}],
  ] as [string, Record<string, string>, Record<string, string>][])(
    "推測されにくい値を%sで書いていても止めない",
    (_label, spelled, lines) => {
      const { status, dockerCalls } = runMake("azure-config-update", { ...validEnv, ...spelled }, lines);
      expect(status).toBe(0);
      expect(dockerCalls).toContain("az containerapp update --name api");
    },
  );
});

describeWithMake("ビルド・デプロイを含むターゲットは、どの確認でも docker を呼ぶ前に止まる", () => {
  // azure-setup-all・azure-update-deployment は、環境変数の設定より前にイメージのビルド・push・
  // 外部公開のデプロイを行う。azure-fix-admin は admin のイメージを作り直して push する。
  // どの確認も、それより前に効いていることを 1 つずつ見る
  // azure-build・azure-deploy は docs/deployment/azure.md の「手動ステップバイステップのデプロイ」で個別に呼ぶ
  const targets = ["azure-setup-all", "azure-update-deployment", "azure-fix-admin", "azure-build", "azure-deploy"];
  const cases = targets.flatMap((target) =>
    brokenValues.map(([label, broken]) => [target, label, broken] as [string, string, Record<string, string>]),
  );

  it.each(cases)("%s: %s なら docker を呼ばない", (target, _label, broken) => {
    const { status, dockerCalls } = runMake(target, { ...validEnv, ...broken });
    expect(status).not.toBe(0);
    expect(dockerCalls).toBe("");
  });

  it.each(targets)("%s は .env.example のままの値（固定の鍵・空の Basic 認証）では docker を呼ばない", (target) => {
    const { status, dockerCalls } = runMake(target, {});
    expect(status).not.toBe(0);
    expect(dockerCalls).toBe("");
  });

  it("azure-fix-admin は値を設定していれば admin を作り直し、鍵はビルド時に渡さない", () => {
    const { status, dockerCalls } = runMake("azure-fix-admin", validEnv);
    expect(status).toBe(0);
    expect(dockerCalls).toMatch(/^build .*azurecr\.io\/admin:latest/m);
    // 鍵は admin のサーバー側が実行時の環境変数から読む。build-arg にするとイメージの設定に残る
    expect(dockerCalls).not.toContain(validEnv.ADMIN_API_KEY);
    // 値の無い --build-arg（環境変数から取る書き方）が戻っても気づけるよう、名前でも確かめる
    expect(dockerCalls).not.toMatch(/--build-arg (NEXT_PUBLIC_)?ADMIN_API_KEY/);
  });

  it("azure-fix-admin は、azure-build と同じ Dockerfile・場所・画面の設定で admin をビルドする", () => {
    // docker は身代わりなので、渡す場所の誤り（Dockerfile がコピーするルートのファイルが無い）は引数で確かめる（#1369）
    const { dockerCalls } = runMake("azure-fix-admin", validEnv, {
      // NEXT_PUBLIC_USE_AZURE は .env.example に無いので、行を足す
      NEXT_PUBLIC_LOCAL_LLM_ADDRESS: "NEXT_PUBLIC_LOCAL_LLM_ADDRESS=llm.example:1234\nNEXT_PUBLIC_USE_AZURE=true",
    });
    const build = dockerCalls.split("\n").find((line) => line.startsWith("build ")) ?? "";
    expect(build).toContain("-f ./apps/admin/Dockerfile ");
    expect(build).toMatch(/azurecr\.io\/admin:latest \.$/);
    // 渡さないと、azure-build で焼き込んだ設定が消えたイメージで上書きする
    expect(build).toContain("--build-arg NEXT_PUBLIC_USE_AZURE=true ");
    expect(build).toContain("--build-arg NEXT_PUBLIC_LOCAL_LLM_ADDRESS=llm.example:1234 ");
  });
});
