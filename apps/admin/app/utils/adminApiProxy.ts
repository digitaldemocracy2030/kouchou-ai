import { getAdminApiKey } from "@/app/utils/adminApiKey";
import { ADMIN_API_KEY_MISSING_MESSAGE, getApiBaseUrl } from "@/app/utils/api";
import { NextResponse } from "next/server";

/**
 * ブラウザから呼ぶ Route Handler で、api の管理向け GET を中継する。
 * 管理キーはサーバー側で付け、ブラウザには渡さない（#547）。api の status と JSON 本文をそのまま返す。
 */
export async function proxyAdminGet(path: string, failureDetail: string): Promise<NextResponse> {
  const adminApiKey = getAdminApiKey();
  if (!adminApiKey) {
    return NextResponse.json({ detail: ADMIN_API_KEY_MISSING_MESSAGE }, { status: 500 });
  }
  const baseUrl = getApiBaseUrl();
  if (!baseUrl) {
    return NextResponse.json({ detail: "API base URL is not configured" }, { status: 500 });
  }

  try {
    const response = await fetch(`${baseUrl}${path}`, {
      headers: { "x-api-key": adminApiKey },
      cache: "no-store",
    });
    const data = await response.json().catch(() => ({}));
    return NextResponse.json(data, { status: response.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.error(failureDetail, error);
    return NextResponse.json({ detail: failureDetail }, { status: 500 });
  }
}
