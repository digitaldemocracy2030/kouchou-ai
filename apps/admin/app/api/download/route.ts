import { getAdminApiKey } from "@/app/utils/adminApiKey";
import { ADMIN_API_KEY_MISSING_MESSAGE, getApiBaseUrl } from "@/app/utils/api";
import type { NextRequest } from "next/server";
import { StaticBuildTimeoutError, requestStaticBuild, staticBuildTimeoutMs } from "./requestStaticBuild";

function jsonResponse(status: number, message: string): Response {
  return new Response(JSON.stringify({ message }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// 失敗の理由を読むのを待つ上限。応答の途中で止まっても、すぐに失敗を返す
const FAILURE_DETAIL_TIMEOUT_MS = 5000;

type ExportTarget = { url: string; body: string; headers?: Record<string, string> };

/**
 * 書き出しの担当を STATIC_EXPORT_BACKEND で選ぶ。設定が足りなければ、理由（文字列）を返す。
 * api は事前ビルド済みの画面から組み立て、static-site-builder（未設定のとき）は書き出すたびにビルドする。
 */
function resolveExportTarget(slugs: unknown): ExportTarget | string {
  const backend = process.env.STATIC_EXPORT_BACKEND || "static-site-builder";
  if (backend === "static-site-builder") {
    return { url: `${process.env.CLIENT_STATIC_BUILD_BASEPATH}/build`, body: JSON.stringify({ slugs }) };
  }
  if (backend !== "api") {
    return "STATIC_EXPORT_BACKEND には static-site-builder か api を設定してください";
  }
  const adminApiKey = getAdminApiKey();
  if (!adminApiKey) {
    return ADMIN_API_KEY_MISSING_MESSAGE;
  }
  return {
    url: `${getApiBaseUrl()}/admin/reports/static-export`,
    // 画面はカンマ区切りの文字列（全件は空文字）で送る。API が全件とみなすのは空の配列だけ
    body: JSON.stringify({
      slugs: String(slugs ?? "")
        .split(",")
        .filter(Boolean),
    }),
    headers: { "x-api-key": adminApiKey },
  };
}

/** 書き出せなかった理由（API の detail）を取り出す。static-site-builder の応答には無い */
async function readFailureDetail(body: ReadableStream<Uint8Array>): Promise<string | undefined> {
  const data = await new Response(body).json().catch(() => undefined);
  return typeof data?.detail === "string" ? data.detail : undefined;
}

export async function POST(req: NextRequest) {
  const { slugs } = await req.json();
  const target = resolveExportTarget(slugs);
  if (typeof target === "string") {
    console.error(target);
    return jsonResponse(500, target);
  }
  const timeoutMs = staticBuildTimeoutMs();
  const abortController = new AbortController();
  let buildRes: Awaited<ReturnType<typeof requestStaticBuild>>;
  try {
    buildRes = await requestStaticBuild(target.url, target.body, {
      timeoutMs,
      signal: AbortSignal.any([req.signal, abortController.signal]),
      headers: target.headers,
    });
  } catch (error) {
    if (error instanceof StaticBuildTimeoutError) {
      console.error(`Static build timed out after ${timeoutMs}ms`);
      return jsonResponse(
        504,
        `静的ビルドが待ち時間の上限（${timeoutMs / 1000} 秒）内に終わりませんでした（CLIENT_STATIC_BUILD_TIMEOUT_SECONDS で変更できます）`,
      );
    }
    console.error("Static build request failed:", error);
    return jsonResponse(502, "Build failed");
  }

  if (buildRes.status < 200 || buildRes.status >= 300) {
    const timer = setTimeout(() => abortController.abort(), FAILURE_DETAIL_TIMEOUT_MS);
    const detail = await readFailureDetail(buildRes.body);
    clearTimeout(timer);
    console.error(`Static export failed with status ${buildRes.status}: ${detail ?? "no detail"}`);
    return detail ? jsonResponse(buildRes.status, detail) : jsonResponse(500, "Build failed");
  }

  const nowDateTime = new Date()
    .toLocaleString("ja-JP", {
      timeZone: "Asia/Tokyo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    })
    .replace(/(\/|\s)/g, "-")
    .replace(/:/g, "-");
  const ZIP_FILE_NAME = `kouchou-ai-${nowDateTime}.zip`;

  // 指定のうち書き出さなかった slug（API だけが付ける）
  const skippedSlugs = buildRes.headers["x-skipped-slugs"];

  return new Response(buildRes.body, {
    status: 200,
    headers: {
      "Content-Type": "application/zip",
      "Content-Disposition": `attachment; filename=${ZIP_FILE_NAME}`,
      ...(typeof skippedSlugs === "string" && { "X-Skipped-Slugs": skippedSlugs }),
    },
  });
}
