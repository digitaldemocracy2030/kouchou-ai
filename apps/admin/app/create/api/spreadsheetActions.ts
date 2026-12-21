"use server";

import { getAdminApiKey } from "@/app/utils/adminApiKey";
import { getApiBaseUrl } from "@/app/utils/api";
import type { SpreadsheetComment } from "../types";

// 管理キーをブラウザに渡さないよう、スプレッドシートの取り込みは Server Action から api を呼ぶ（#547）。
// 本番では Server Action で投げた例外のメッセージが伏せられるので、失敗は値で返し、
// メッセージからの言い換え（handleApiError）は呼び出し側の spreadsheet.ts で行う。
type ActionResult<T> = { ok: true; data: T } | { ok: false; message: string };

// useDetail: api が返した detail をメッセージにする（取り込みのみ。Google 側のエラーを言い換えに使う）
async function callAdminApi<T>(
  path: string,
  init: RequestInit,
  fallbackMessage: string,
  useDetail = false,
): Promise<ActionResult<T>> {
  try {
    const response = await fetch(`${getApiBaseUrl()}${path}`, {
      ...init,
      headers: { ...init.headers, "x-api-key": getAdminApiKey() },
      cache: "no-store",
    });
    if (!response.ok) {
      if (!useDetail) return { ok: false, message: fallbackMessage };
      const errorData = await response.json().catch(() => ({}));
      const detail = typeof errorData?.detail === "string" ? errorData.detail : "";
      return { ok: false, message: detail || fallbackMessage };
    }
    const text = await response.text();
    return { ok: true, data: (text ? JSON.parse(text) : null) as T };
  } catch (error) {
    console.error(error);
    return { ok: false, message: fallbackMessage };
  }
}

export async function importSpreadsheetAction(url: string, fileName: string): Promise<ActionResult<unknown>> {
  return callAdminApi(
    "/admin/spreadsheet/import",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, file_name: fileName }),
    },
    "不明なエラーが発生しました",
    true,
  );
}

export async function getSpreadsheetDataAction(id: string): Promise<ActionResult<{ comments: SpreadsheetComment[] }>> {
  return callAdminApi(
    `/admin/spreadsheet/data/${encodeURIComponent(id)}`,
    { method: "GET" },
    "スプレッドシートデータの取得に失敗しました",
  );
}

export async function deleteSpreadsheetDataAction(id: string): Promise<ActionResult<unknown>> {
  return callAdminApi(`/admin/inputs/${encodeURIComponent(id)}`, { method: "DELETE" }, "データのクリアに失敗しました");
}
