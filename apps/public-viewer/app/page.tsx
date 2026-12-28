import { ApiConnectionError } from "@/components/ApiConnectionError";
import { ReportListShell } from "@/components/report/ReportListShell";
import { ReportListView } from "@/components/report/ReportListView";
import { Reporter } from "@/components/reporter/Reporter";
import type { Meta, Report } from "@/type";
import type { Metadata } from "next";
import { connection } from "next/server";
import { getApiBaseUrl } from "./utils/api";
import {
  createStaticBuildFetchError,
  isStaticExportBuild,
  isStaticShellBuild,
  parseBuildSlugs,
} from "./utils/static-build";

export const revalidate = 300;

export async function generateMetadata(): Promise<Metadata> {
  if (!isStaticExportBuild()) {
    await connection();
  }

  // shell ビルドはビルド時に API を読まない。
  if (isStaticShellBuild()) {
    // The Python packager and shell navigation own per-report head metadata.
    return {};
  }

  try {
    const metaResponse = await fetch(`${getApiBaseUrl()}/meta/metadata.json`);
    const meta: Meta = await metaResponse.json();

    const { getMetadataBase } = await import("@/app/utils/image-src");

    const metadata: Metadata = {
      title: meta.reporter ? `${meta.reporter}のレポート一覧 - 広聴AI` : "レポート一覧 - 広聴AI",
      description: meta.message || "",
      openGraph: {
        // metadataBase がベースパスを含むので、ここではベースパスを付けない
        images: ["/meta/ogp.png"],
      },
    };

    // og:image などの相対 URL を公開先の絶対 URL に解決させる（静的エクスポート時も必要）
    const metadataBase = getMetadataBase();
    if (metadataBase) {
      metadata.metadataBase = metadataBase;
    }

    return metadata;
  } catch (_e) {
    console.error("Failed to fetch metadata for generateMetadata:", _e);
    return {
      title: "広聴AI",
    };
  }
}

export default async function Page() {
  if (!isStaticExportBuild()) {
    await connection();
  }

  // shell ビルドではレポート一覧を実行時に同梱 JSON から読む。
  if (isStaticShellBuild()) {
    return <ReportListShell />;
  }

  try {
    const metaResponse = await fetch(`${getApiBaseUrl()}/meta/metadata.json`);
    const reportsResponse = await fetch(`${getApiBaseUrl()}/reports`, {
      headers: {
        "x-api-key": process.env.NEXT_PUBLIC_PUBLIC_API_KEY || "",
        "Content-Type": "application/json",
      },
    });
    // 401 や 500 の応答も JSON なので、ok を見ないとエラーの本文を一覧として描いてしまう
    if (!metaResponse.ok) {
      throw new Error(`Failed to fetch /meta/metadata.json: ${metaResponse.status} ${metaResponse.statusText}`);
    }
    if (!reportsResponse.ok) {
      throw new Error(`Failed to fetch /reports: ${reportsResponse.status} ${reportsResponse.statusText}`);
    }
    const meta: Meta = await metaResponse.json();
    let reports: Report[] = await reportsResponse.json();

    const buildSlugs = parseBuildSlugs();
    if (buildSlugs.length > 0) {
      reports = reports.filter((report) => buildSlugs.includes(report.slug));
    }

    return <ReportListView reports={reports} meta={meta} reporter={<Reporter meta={meta} />} />;
  } catch (e) {
    // 静的書き出しでは、エラー画面をトップページとして焼き込まずにビルドを止める
    if (isStaticExportBuild()) {
      throw createStaticBuildFetchError(e);
    }
    const apiUrl = getApiBaseUrl();
    const errorMessage = e instanceof Error ? e.message : String(e);
    return (
      <main>
        <ApiConnectionError apiUrl={apiUrl} errorMessage={errorMessage} isServerSide={true} />
      </main>
    );
  }
}
