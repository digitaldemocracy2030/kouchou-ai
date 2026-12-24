import { proxyAdminGet } from "@/app/utils/adminApiProxy";

// レポートカードの進捗表示が数秒ごとに呼ぶ（useReportProgressPolling）
export async function GET(_: Request, context: { params: Promise<{ slug: string }> }) {
  const { slug } = await context.params;
  return proxyAdminGet(`/admin/reports/${encodeURIComponent(slug)}/status/step-json`, "Failed to fetch report status");
}
