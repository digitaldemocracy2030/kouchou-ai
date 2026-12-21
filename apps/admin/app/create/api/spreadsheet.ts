import type { SpreadsheetComment } from "../types";
import { handleApiError } from "../utils/error-handler";
import { deleteSpreadsheetDataAction, getSpreadsheetDataAction, importSpreadsheetAction } from "./spreadsheetActions";

/**
 * スプレッドシートをインポートする
 */
export async function importSpreadsheet(url: string, fileName: string): Promise<void> {
  const result = await importSpreadsheetAction(url, fileName).catch((error: unknown) => ({
    ok: false as const,
    message: error instanceof Error ? error.message : "",
  }));
  if (!result.ok) {
    throw handleApiError(new Error(result.message), "スプレッドシートのインポートに失敗しました");
  }
}

/**
 * スプレッドシートのデータを取得する
 */
export async function getSpreadsheetData(id: string): Promise<{ comments: SpreadsheetComment[] }> {
  const result = await getSpreadsheetDataAction(id).catch((error: unknown) => ({
    ok: false as const,
    message: error instanceof Error ? error.message : "",
  }));
  if (!result.ok) {
    throw handleApiError(new Error(result.message), "スプレッドシートデータの取得に失敗しました");
  }
  return result.data;
}

/**
 * スプレッドシートのデータを削除する
 */
export async function deleteSpreadsheetData(id: string): Promise<void> {
  const result = await deleteSpreadsheetDataAction(id).catch((error: unknown) => ({
    ok: false as const,
    message: error instanceof Error ? error.message : "",
  }));
  if (!result.ok) {
    throw handleApiError(new Error(result.message), "データのクリアに失敗しました");
  }
}
