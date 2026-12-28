import { execFileSync, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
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

/** 書き出しを始め、届いた zip を展開した場所を返す */
async function exportSite(admin: Page, name: string, start: () => Promise<void>) {
  const downloading = admin.waitForEvent("download", { timeout: 60_000 });
  await start();
  const zip = test.info().outputPath(`${name}.zip`);
  await (await downloading).saveAs(zip);
  const site = test.info().outputPath(name);
  execFileSync("python3", ["-m", "zipfile", "-e", zip, site]);
  return site;
}

test("CSV からレポートを作り、公開し、公開画面で読み、HTML に書き出し、非公開に戻せる", async ({ page, context }) => {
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

  await test.step("書き出した HTML を静的に配信すると、API なしで一覧と詳細を読める", async () => {
    await page.goto("/");
    await page.waitForLoadState("networkidle");
    const site = await exportSite(page, "all", () =>
      page.getByRole("button", { name: "全レポートをエクスポート" }).click(),
    );

    // JavaScript を実行しないクローラーにも説明文が届く
    expect(readFileSync(path.join(site, slug, "index.html"), "utf-8")).toContain(
      '<meta name="description" content="偽のAIによる要約です。話題はバス・公園・図書館です。"/>',
    );

    // docs/development/static-shell-export.md の手順と同じ配信のしかた
    const server = spawn("python3", ["-m", "http.server", "13300", "--bind", "127.0.0.1", "--directory", site], {
      stdio: "ignore",
    });
    try {
      const origin = "http://127.0.0.1:13300";
      const exported = await context.newPage();
      const outside: string[] = [];
      exported.on("pageerror", (error) => viewerErrors.push(error.message));
      exported.on("request", (request) => {
        // フォントは公開画面と同じく Google Fonts から読む
        const allowed = [`${origin}/`, "https://fonts.googleapis.com/", "https://fonts.gstatic.com/"];
        const url = request.url();
        if (/^https?:/.test(url) && !allowed.some((prefix) => url.startsWith(prefix))) outside.push(url);
      });

      await expect(async () => {
        await exported.goto(`${origin}/`);
      }).toPass({ timeout: 15_000 });
      await exported.waitForLoadState("networkidle");
      await exported.getByText(title).click();
      await expect(exported).toHaveURL(`${origin}/${slug}/`);
      await expect(exported.getByRole("heading", { name: title })).toBeVisible();
      await expect(exported.getByText("偽のAIによる要約です。話題はバス・公園・図書館です。")).toBeVisible();
      await expect(exported.locator(".js-plotly-plot").first()).toBeVisible();

      // 一覧から移動したときだけでなく、URL を直接開いても読める
      await exported.goto(`${origin}/${slug}/`);
      await exported.waitForLoadState("networkidle");
      await expect(exported.getByRole("heading", { name: title })).toBeVisible();

      // イメージを作るときは API がないので、エラー画面が焼き込まれていないことも見る
      await exported.goto(`${origin}/faq/`);
      await exported.waitForLoadState("networkidle");
      await expect(exported.getByRole("heading", { name: "よくあるご質問" })).toBeVisible();
      await expect(exported.getByRole("contentinfo")).toBeVisible();
      expect(outside, "配布物の外への通信").toEqual([]);
      await exported.close();
    } finally {
      server.kill();
    }
  });

  await test.step("レポートを 1 件だけ選んで書き出せる", async () => {
    await page.getByTestId(`report-actions-${slug}`).click();
    const site = await exportSite(page, "single", () => page.getByRole("menuitem", { name: "HTML書き出し" }).click());
    expect(existsSync(path.join(site, slug, "index.html"))).toBe(true);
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
