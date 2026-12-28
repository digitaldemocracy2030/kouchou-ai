import { randomUUID } from "node:crypto";
import path from "node:path";
import { type Page, expect, test } from "@playwright/test";
import { CreateReportPage } from "../../pages/admin/create-report";

const VIEWER = "http://localhost:13200";

async function setVisibility(admin: Page, from: string, to: string) {
  const button = admin.getByRole("button", { name: "公開設定を変更" });
  await expect(button).toHaveCount(1);
  await button.click();
  await admin.getByRole("menuitem", { name: to, exact: true }).click();
  // 開き直した画面に変更後の状態が出れば、API に保存されている
  await expect(async () => {
    await admin.reload();
    await admin.waitForLoadState("networkidle");
    await button.hover();
    await expect(admin.getByRole("tooltip")).toHaveText(to, { timeout: 2_000 });
  }, `公開状態が「${from}」から「${to}」に変わる`).toPass({ timeout: 30_000 });
}

test("CSV からレポートを作り、公開し、公開画面で読み、非公開に戻せる", async ({ page, context }) => {
  const slug = `e2e-${randomUUID()}`;
  const title = `市民の要望 ${slug}`;
  const viewerErrors: string[] = [];

  await test.step("管理画面で CSV を選び、作成を始める", async () => {
    await page.goto("/create");
    await page.waitForLoadState("networkidle");
    await page.getByRole("textbox", { name: "ID", exact: true }).fill(slug);
    await page.getByLabel("タイトル（省略可）", { exact: true }).fill(title);
    await new CreateReportPage(page).uploadCsvFile(path.resolve(__dirname, "../comments.csv"));
    await expect(page.getByRole("combobox", { name: "コメントカラム選択" })).toHaveValue("comment");
    await page.getByRole("button", { name: "作成前の確認へ" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("コメント件数：30件（非空：30件）")).toBeVisible();
    await dialog.getByRole("button", { name: "未確認のまま作成を開始" }).click();
    await expect(page).toHaveURL("/");
    await expect(page.getByText(title)).toBeVisible();
  });

  await test.step("分析が最後まで終わり、画面が自動で完了に変わる", async () => {
    const done = page.getByRole("button", { name: "公開設定を変更" });
    const failed = page.getByText("エラーが発生しました。レポート生成設定を調整してください。");
    // 新しいコンテナの 1 回目は、UMAP の計算の準備（コンパイル）だけで 1〜2 分かかる
    await expect(done.or(failed)).toBeVisible({ timeout: 8 * 60_000 });
    await expect(failed).toHaveCount(0);
  });

  const viewer = await context.newPage();
  viewer.on("pageerror", (error) => viewerErrors.push(error.message));

  await test.step("公開画面に、要約・意見グループ・件数が出る", async () => {
    await viewer.goto(`${VIEWER}/${slug}/`);
    await viewer.waitForLoadState("networkidle");
    await expect(viewer.getByRole("heading", { name: title })).toBeVisible();
    await expect(viewer.getByText("偽のAIによる要約です。話題はバス・公園・図書館です。")).toBeVisible();
    await expect(viewer.getByText(/30\s*件/).first()).toBeVisible();
    for (const topic of ["バス", "公園", "図書館"]) {
      await expect(viewer.getByRole("heading", { name: `${topic}の要望` }).first()).toBeVisible();
    }
    await expect(viewer.locator(".js-plotly-plot").first()).toBeVisible();
  });

  await test.step("限定公開の間は一覧に出ず、公開すると出る", async () => {
    await viewer.goto(`${VIEWER}/`);
    await viewer.waitForLoadState("networkidle");
    await expect(viewer.getByText(title)).toHaveCount(0);
    await setVisibility(page, "限定公開", "公開");
    await viewer.reload();
    await viewer.getByText(title).click();
    await expect(viewer.getByRole("heading", { name: title })).toBeVisible();
  });

  await test.step("調査概要を直した直後に開かれても、集計が終われば公開画面に反映される", async () => {
    const intro = "公開した後に直した調査概要です。";
    await page.getByRole("button", { name: "report-actions" }).click();
    await page.getByRole("menuitem", { name: "レポート名編集" }).click();
    await page.locator('textarea[name="intro"]').fill(intro);
    await page.getByRole("button", { name: "保存" }).click();
    await expect(page.locator('textarea[name="intro"]')).toHaveCount(0);
    // 集計のやり直しが終わる前から開き続ける。古い本文がキャッシュに残ると、5 分ほど直らない
    await expect(async () => {
      await viewer.goto(`${VIEWER}/${slug}/`);
      await viewer.waitForLoadState("networkidle");
      await expect(viewer.getByText(intro)).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 90_000 });
  });

  await test.step("非公開にすると、URL を知っていても読めない", async () => {
    await setVisibility(page, "公開", "非公開");
    await expect(async () => {
      const response = await viewer.goto(`${VIEWER}/${slug}/`);
      expect(response?.status()).toBe(404);
    }).toPass({ timeout: 30_000 });
    await expect(viewer.getByText("偽のAIによる要約です")).toHaveCount(0);
  });

  expect(viewerErrors, "公開画面の JavaScript のエラー").toEqual([]);
});
