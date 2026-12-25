"use server";

import { getAdminApiKey } from "@/app/utils/adminApiKey";
import { getApiBaseUrl } from "@/app/utils/api";

export async function updateReportConfig(reportSlug: string, formData: FormData) {
  const encodedReportSlug = encodeURIComponent(reportSlug);
  const question = formData.get("question") as string;
  const intro = formData.get("intro") as string;

  try {
    const response = await fetch(`${getApiBaseUrl()}/admin/reports/${encodedReportSlug}/config`, {
      method: "PATCH",
      headers: {
        "x-api-key": getAdminApiKey(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        question,
        intro,
      }),
    });

    if (!response.ok) {
      const errorData = await response.json();
      return { success: false, error: errorData.detail || "メタデータの更新に失敗しました" };
    }

    return { success: true };
  } catch (error) {
    return { success: false, error: "メタデータの更新に失敗しました" };
  }
}
