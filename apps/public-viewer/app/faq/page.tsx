import { ApiConnectionError } from "@/components/ApiConnectionError";
import { Footer } from "@/components/Footer";
import { Header } from "@/components/Header";
import { ShellFooter } from "@/components/ShellFooter";
import type { Meta } from "@/type";
import { Box } from "@chakra-ui/react";
import { connection } from "next/server";
import { getApiBaseUrl } from "../utils/api";
import { isStaticExportBuild, isStaticShellBuild } from "../utils/static-build";
import { Contact } from "./Contact";
import { Faq } from "./Faq";

async function loadFooter() {
  // shell ビルドはビルド時に API を読まない。フッターの情報は実行時に同梱 JSON から読む。
  if (isStaticShellBuild()) {
    return <ShellFooter />;
  }

  const metaResponse = await fetch(`${getApiBaseUrl()}/meta/metadata.json`, {
    next: { tags: ["meta"] },
  });
  const meta: Meta = await metaResponse.json();
  return <Footer meta={meta} />;
}

export default async function Page() {
  if (!isStaticExportBuild()) {
    await connection();
  }

  try {
    const footer = await loadFooter();

    return (
      <>
        <Header />
        <Box as="main" className="container" bg="#EFF6FF" pb="24">
          <Box mx="auto" maxW="1024px">
            <Faq />
            <Contact />
          </Box>
        </Box>
        {footer}
      </>
    );
  } catch (e) {
    const apiUrl = getApiBaseUrl();
    const errorMessage = e instanceof Error ? e.message : String(e);
    return (
      <main>
        <ApiConnectionError apiUrl={apiUrl} errorMessage={errorMessage} isServerSide={true} />
      </main>
    );
  }
}
