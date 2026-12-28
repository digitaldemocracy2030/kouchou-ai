import path from "node:path";
import { expect, test } from "@playwright/test";
import { CreateReportPage } from "../../pages/admin/create-report";

/**
 * 広聴AI 管理画面テストスイート
 *
 * このファイルは管理画面（http://localhost:4000）の主要な機能をテストします。
 * 管理画面は admin で実装されており、レポート作成やパイプライン設定を行います。
 */

test.describe("管理画面 - 初期表示とナビゲーション", () => {
  test("トップページが正常に表示される", async ({ page }) => {
    await page.goto("/");
    await page.waitForLoadState("networkidle");

    // ページタイトルを確認
    await expect(page).toHaveTitle(/デジタル民主主義|広聴|Kouchou/);
  });

  test("レポート作成ページに遷移できる", async ({ page }) => {
    await page.goto("/create");
    await page.waitForLoadState("networkidle");

    // レポート作成ページの見出しが表示される
    await expect(page.getByRole("heading", { name: "新しいレポートを作成する" })).toBeVisible();

    // ヘッダーのロゴが表示される
    await expect(page.getByRole("img", { name: "広聴AI" })).toBeVisible();
  });
});

test.describe("管理画面 - レポート作成フロー", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/create");
    await page.waitForLoadState("networkidle");
  });

  test("レポート作成画面の初期表示", async ({ page }) => {
    // ページタイトルの確認
    await expect(page.getByRole("heading", { name: "新しいレポートを作成する" })).toBeVisible();

    // タブの確認
    await expect(page.getByRole("tab", { name: "CSVファイル" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Googleスプレッドシート" })).toBeVisible();

    // レポート生成設定ボタンの確認
    await expect(page.getByRole("button", { name: "レポート生成設定" })).toBeVisible();

    // 作成開始ボタンの確認
    await expect(page.getByRole("button", { name: "作成前の確認へ" })).toBeVisible();

    // 料金に関する注意書きの確認
    await expect(page.getByText("有料のAIプロバイダーの場合は作成する度にAPI利用料がかかります")).toBeVisible();
  });

  for (const width of [1280, 375]) {
    test(`CSVを確認して戻れる（${width}px）。API確認は明示操作で実行する`, async ({ page }) => {
      await page.setViewportSize({ width, height: 720 });
      await page.getByLabel("タイトル（省略可）", { exact: true }).fill("確認テスト");
      await new CreateReportPage(page).uploadCsvFile(path.resolve(__dirname, "../../fixtures/sample.csv"));
      await expect(page.getByRole("combobox", { name: "コメントカラム選択" })).toHaveValue("comment");
      await page.getByRole("button", { name: "作成前の確認へ" }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeVisible();
      await expect(dialog.getByRole("button", { name: "設定に戻る" })).toBeInViewport();
      await expect(dialog.getByText("コメント件数：3件（非空：3件）")).toBeVisible();
      await expect(dialog.getByText("未確認", { exact: true })).toBeVisible();
      // 費用の目安（#79）: ダミーサーバーはカタログの単価を返すので、3 件なら 100 円未満の帯と内訳が出る
      await expect(dialog.getByText("費用：100円未満の見込み")).toBeVisible();
      await expect(
        dialog.getByText("内訳 チャット：$0.01未満（gpt-5.6-luna）／埋め込み：$0.01未満（text-embedding-3-small）"),
      ).toBeVisible();
      await expect(dialog.getByText(/実際の料金を保証するものではありません/)).toBeVisible();
      await test
        .info()
        .attach("作成前確認", { body: await page.screenshot({ animations: "disabled" }), contentType: "image/png" });
      await dialog.getByRole("button", { name: "API接続を確認する" }).click();
      await expect(dialog.getByText("OK（表示中の設定でチャット接続確認済み）")).toBeVisible();
      await dialog.getByRole("button", { name: "設定に戻る" }).click();
      await expect(dialog).not.toBeVisible();
      await expect(page.getByLabel("タイトル（省略可）", { exact: true })).toHaveValue("確認テスト");
      await page.getByRole("button", { name: "作成前の確認へ" }).click();
      await expect(dialog.getByText("未確認", { exact: true })).toBeVisible();
    });
  }

  for (const width of [1280, 375]) {
    test(`Polisのcomments.csvを読み込み、除外済みを外して確認画面へ進める（${width}px）`, async ({ page }) => {
      await page.setViewportSize({ width, height: 720 });
      await page.getByRole("tab", { name: "Polis" }).click();
      await page
        .getByLabel("コメント（comments.csv）")
        .setInputFiles(path.resolve(__dirname, "../../fixtures/polis-comments.csv"));
      await expect(page.getByText("分析対象 2 件／Polisで除外済み 1 件／本文が空欄 0 件")).toBeVisible();
      await expect(page.getByRole("checkbox", { name: "Polis 賛成票" })).not.toBeChecked();
      await page.getByRole("checkbox", { name: "Polis 賛成票" }).check();
      await test.info().attach("Polisの読み込み", {
        body: await page.screenshot({ animations: "disabled" }),
        contentType: "image/png",
      });
      await page.getByRole("button", { name: "作成前の確認へ" }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByText("入力元：Polis")).toBeVisible();
      await expect(dialog.getByText("コメント件数：2件（非空：2件）")).toBeVisible();
    });
  }

  for (const width of [1280, 375]) {
    test(`Polisの参加者を選ぶと、近い人との共通回答と警告を表示する（${width}px）`, async ({ page }) => {
      await page.setViewportSize({ width, height: 720 });
      await page.getByRole("tab", { name: "Polis" }).click();
      const csv = (name: string, text: string) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });
      const ids = [1, 2, 3, 4, 5, 6];
      await page
        .getByLabel("コメント（comments.csv）")
        .setInputFiles(
          csv(
            "comments.csv",
            `comment-id,agrees,disagrees,moderated,comment-body\n${ids.map((id) => `${id},1,0,1,意見${id}`).join("\n")}`,
          ),
        );
      // 10 と 11 は 5 件に共通して回答し、12 は誰とも共通の回答が無い
      await page
        .getByLabel(/^参加者別投票/)
        .setInputFiles(
          csv(
            "participants-votes.csv",
            `participant,group-id,${ids.join(",")}\n10,0,1,1,1,-1,0,\n11,0,1,1,-1,-1,1,\n12,1,,,,,,1`,
          ),
        );
      await page.getByRole("button", { name: "参加者の散布図を開く" }).click();
      await expect(page.getByText("点が近くても、投票が似ているとは限りません")).toBeVisible();
      await expect(page.getByText(/延べ 6 組）のうち、66\.7%は/)).toBeVisible();

      await page.getByLabel("参加者", { exact: true }).selectOption("10");
      const rows = page.getByRole("table", { name: "近い参加者との共通回答" }).getByRole("row");
      await expect(rows.filter({ hasText: /^11/ }).getByRole("cell")).toHaveText(["11", "5", "3", "1", "1"]);
      await expect(rows.filter({ hasText: /^12/ }).getByRole("cell")).toHaveText(["12", "0（なし）", "0", "0", "0"]);
      await expect(page.getByText(/2人のうち1人は、共通回答が5件未満です（うち1人は0件）/)).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    });
  }

  test("入力データタブが表示される", async ({ page }) => {
    // タブの確認
    await expect(page.getByRole("tab", { name: "CSVファイル" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Googleスプレッドシート" })).toBeVisible();
  });

  test("CSVファイルタブが選択されている", async ({ page }) => {
    // CSVファイルタブがデフォルトで選択されている
    const csvTab = page.getByRole("tab", { name: "CSVファイル" });
    await expect(csvTab).toBeVisible();

    // タブの選択状態を確認（aria-selected属性）
    await expect(csvTab).toHaveAttribute("aria-selected", "true");
  });

  test("Googleスプレッドシートタブに切り替えられる", async ({ page }) => {
    // Googleスプレッドシートタブをクリック
    await page.getByRole("tab", { name: "Googleスプレッドシート" }).click();

    // タブが選択されたことを確認
    await expect(page.getByRole("tab", { name: "Googleスプレッドシート" })).toHaveAttribute("aria-selected", "true");
  });

  test("レポート生成設定ボタンをクリックできる", async ({ page }) => {
    // レポート生成設定ボタンが存在することを確認
    const settingsButton = page.getByRole("button", { name: "レポート生成設定" });
    await expect(settingsButton).toBeVisible();
    await settingsButton.click();
  });

  test("必須項目が未入力の場合は作成ボタンをクリックするとエラーが表示される", async ({ page }) => {
    // 何も入力せずに作成ボタンをクリック
    await page.getByRole("button", { name: "作成前の確認へ" }).click();

    // エラーメッセージの確認（toaster による表示）
    // ※Chakra UIのtoasterはalert roleで表示される
    await expect(page.getByText("入力エラー")).toBeVisible({ timeout: 5000 });
  });

  for (const [name, reportId, message] of [
    ["使用できない文字", "Invalid_id", "IDは英小文字、数字、ハイフンのみ使用できます"],
    ["256文字", "a".repeat(256), "IDは255文字以内で入力してください"],
  ]) {
    test(`IDが${name}の場合に入力エラーを表示する`, async ({ page }) => {
      const idField = page.getByRole("textbox", { name: "ID", exact: true });
      await idField.fill(reportId);
      await expect(idField).toHaveAttribute("aria-invalid", "true");
      await expect(page.getByText(message, { exact: true })).toBeVisible();
      await page.getByRole("button", { name: "作成前の確認へ" }).click();
      await expect(page.getByText("IDが無効です", { exact: true })).toBeVisible();
      await expect(page.getByRole("dialog")).not.toBeVisible();
    });
  }
});

test.describe("管理画面 - レスポンシブデザイン", () => {
  const viewports = [
    { name: "デスクトップ", width: 1920, height: 1080 },
    { name: "タブレット", width: 768, height: 1024 },
    { name: "モバイル", width: 375, height: 667 },
  ];

  for (const viewport of viewports) {
    test(`${viewport.name}サイズでの表示確認`, async ({ page }) => {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.goto("/create");
      await page.waitForLoadState("networkidle");

      // ページタイトルが表示されることを確認
      await expect(page.getByRole("heading", { name: "新しいレポートを作成する" })).toBeVisible();

      // ヘッダーのロゴが表示されることを確認
      await expect(page.getByRole("img", { name: "広聴AI" })).toBeVisible();
    });
  }
});

test.describe("管理画面 - パフォーマンス", () => {
  test("ページの初期読み込み時間", async ({ page }) => {
    const startTime = Date.now();
    await page.goto("/create");
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("heading", { name: "新しいレポートを作成する" })).toBeVisible();
    const loadTime = Date.now() - startTime;

    // 10秒以内に読み込まれることを確認（Next.jsの初回起動を考慮）
    expect(loadTime).toBeLessThan(10000);
  });
});

/**
 * 注意事項:
 * - 上記のテストは実際のUIコード（apps/admin/app）に基づいて作成されています
 * - サーバーが http://localhost:4000 で起動している必要があります
 * - テストを実行する前に `docker compose up` または `cd apps/admin && pnpm run dev` でサーバーを起動してください
 * - 一部のテストはAPI応答に依存するため、APIサーバー（port 8000）も起動している必要があります
 */
