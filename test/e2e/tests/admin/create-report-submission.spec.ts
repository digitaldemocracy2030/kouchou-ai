import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const spreadsheetRows: unknown[] = JSON.parse(
  readFileSync(path.resolve(__dirname, "../../fixtures/admin/spreadsheet-rows.json"), "utf-8"),
);

test("スプレッドシートで選んだ列と変更したAI設定が作成APIに届く", async ({ page, request }) => {
  const id = `e2e-create-${randomUUID()}`;
  const spreadsheetUrl = "https://docs.google.com/spreadsheets/d/e2e-test-sheet/edit";
  // 取り込みは admin の Server Action からダミーAPIを呼ぶ（管理キーをブラウザに渡さない、#547）。
  // ダミーAPIはこの行を返し、受け取った取り込みリクエストを e2eSubmittedId で返す。
  const dummyApi = "http://localhost:8002";

  await page.goto("/create");
  await page.waitForLoadState("networkidle");
  await page.getByRole("textbox", { name: "ID", exact: true }).fill(id);
  await page.getByRole("tab", { name: "Googleスプレッドシート" }).click();
  const sheetPanel = page.getByRole("tabpanel", { name: "Googleスプレッドシート" });
  const importButton = sheetPanel.getByRole("button", { name: "データを取得" });
  await expect(importButton).toBeDisabled();
  await sheetPanel.getByRole("textbox", { name: "スプレッドシートURL" }).fill(spreadsheetUrl);
  await importButton.click();
  // dev サーバーでは、初回の取り込みで Server Action とダミーAPIの経路のコンパイルを待つ
  await expect(sheetPanel.getByText(`スプレッドシートのデータ ${spreadsheetRows.length} 件を取得しました`)).toBeVisible(
    {
      timeout: 30_000,
    },
  );
  const importCaptureUrl = new URL("/admin/spreadsheet/import", dummyApi);
  importCaptureUrl.searchParams.set("e2eSubmittedId", id);
  const imported = await request.get(importCaptureUrl.toString(), { headers: { "x-api-key": "public" } });
  await expect(imported).toBeOK();
  expect(await imported.json()).toEqual({ url: spreadsheetUrl, file_name: id });

  const commentColumn = sheetPanel.getByRole("combobox", { name: "コメントカラム選択" });
  await expect(commentColumn).toHaveValue("comment");
  await commentColumn.selectOption("attribute_opinion");
  await sheetPanel.getByRole("checkbox", { name: "attribute_area" }).check();
  await sheetPanel.getByRole("checkbox", { name: "attribute_zip" }).check();

  const model = "gpt-5.6-terra";
  const workers = 7;
  const prompt = {
    extraction: "要望を抽出してください。",
    initialLabelling: "要望に短いラベルを付けてください。",
    mergeLabelling: "関連するラベルをまとめてください。",
    overview: "ラベルから全体像を要約してください。",
  };
  await page.getByRole("button", { name: "レポート生成設定" }).click();
  await page.getByRole("combobox", { name: "AIモデル", exact: true }).selectOption(model);
  await page.getByRole("spinbutton", { name: "並列実行数" }).fill(String(workers));
  const pubcom = page.getByRole("checkbox", { name: "csv出力モード" });
  await expect(pubcom).toBeChecked();
  await pubcom.press("Space");
  await expect(pubcom).not.toBeChecked();
  await page.getByRole("textbox", { name: "抽出プロンプト" }).fill(prompt.extraction);
  await page.getByRole("textbox", { name: "初期ラベリングプロンプト" }).fill(prompt.initialLabelling);
  await page.getByRole("textbox", { name: "統合ラベリングプロンプト" }).fill(prompt.mergeLabelling);
  await page.getByRole("textbox", { name: "要約プロンプト" }).fill(prompt.overview);

  await page.getByRole("button", { name: "作成前の確認へ" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("コメント列：attribute_opinion")).toBeVisible();
  await expect(dialog.getByText("コメント件数：3件（非空：3件）")).toBeVisible();
  await expect(dialog.getByText("属性列：attribute_area、attribute_zip")).toBeVisible();
  await expect(dialog.getByText("AI：openai / gpt-5.6-terra")).toBeVisible();
  await expect(dialog.getByText("並列数：7")).toBeVisible();
  await dialog.getByRole("button", { name: "未確認のまま作成を開始" }).click();
  await expect(page).toHaveURL("/");

  // 作成は Server Action 経由なので、ダミーAPIが受け取ったHTTPリクエストを検証する。
  const captureUrl = new URL("/admin/reports", dummyApi);
  captureUrl.searchParams.set("e2eSubmittedId", id);
  const submitted = await request.get(captureUrl.toString(), { headers: { "x-api-key": "public" } });
  await expect(submitted).toBeOK();
  const { comments, ...settings } = await submitted.json();
  expect(settings).toMatchObject({
    input: id,
    inputType: "spreadsheet",
    provider: "openai",
    model,
    workers,
    is_pubcom: false,
    prompt,
  });
  expect(comments).toEqual([
    { id: "1", comment: "公園を増やしてほしい", source: null, url: null, attribute_area: "北", attribute_zip: "01234" },
    { id: "2", comment: "バスを増便してほしい", source: null, url: null, attribute_area: "南", attribute_zip: "00999" },
    { id: "3", comment: "駅に屋根がほしい", source: null, url: null, attribute_area: "北", attribute_zip: "00001" },
  ]);
});
