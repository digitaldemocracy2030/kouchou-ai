/**
 * @jest-environment node
 */
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { checkEnvOverrides } from "./instrumentation.server";

describe("checkEnvOverrides", () => {
  const originalEnv = process.env;
  const originalCwd = process.cwd();

  afterEach(() => {
    process.env = originalEnv;
    process.chdir(originalCwd);
    jest.restoreAllMocks();
  });

  it("シェルの値が .env を上書きしていることは警告するが、管理キーの値はログに出さない", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "env-check-"));
    writeFileSync(
      path.join(dir, ".env"),
      "API_BASEPATH=http://from-file\nADMIN_API_KEY=file-secret\nNEXT_PUBLIC_ADMIN_API_KEY=file-legacy\n",
    );
    process.chdir(dir);
    process.env = {
      ...originalEnv,
      API_BASEPATH: "http://from-shell",
      ADMIN_API_KEY: "shell-secret",
      NEXT_PUBLIC_ADMIN_API_KEY: "shell-legacy",
    };
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});

    checkEnvOverrides();

    const output = warn.mock.calls.map((args) => args.join(" ")).join("\n");
    expect(output).toContain("http://from-shell");
    expect(output).toContain("ADMIN_API_KEY:");
    for (const secret of ["file-secret", "shell-secret", "file-legacy", "shell-legacy"]) {
      expect(output).not.toContain(secret);
    }
  });
});
