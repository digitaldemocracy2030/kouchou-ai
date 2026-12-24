import { proxyAdminGet } from "@/app/utils/adminApiProxy";

// 作成・複製画面のモデル一覧（useModelCatalog）。provider と address をそのまま api に渡す
export async function GET(request: Request) {
  const { search } = new URL(request.url);
  return proxyAdminGet(`/admin/models${search}`, "Failed to fetch model catalog");
}
