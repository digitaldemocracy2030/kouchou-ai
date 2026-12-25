import { proxyAdminGet } from "@/app/utils/adminApiProxy";

export async function GET(_: Request, context: { params: Promise<{ slug: string }> }) {
  const { slug } = await context.params;
  return proxyAdminGet(`/admin/reports/${encodeURIComponent(slug)}/config`, "Failed to fetch report config");
}
