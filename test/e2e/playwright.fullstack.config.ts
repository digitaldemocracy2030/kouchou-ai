import { defineConfig, devices } from "@playwright/test";

// 本物の API・分析パイプライン・画面をつないで確かめる E2E。サーバーは scripts/fullstack.sh が起動する。
// 不安定さを隠さないよう、CI でも再試行しない。
export default defineConfig({
  testDir: "./fullstack/tests",
  timeout: 10 * 60 * 1000,
  expect: { timeout: 15 * 1000 },
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: [["html", { outputFolder: "playwright-report", open: "never" }], ["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://localhost:14200",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
