"use client";

import { ApiConnectionError } from "@/components/ApiConnectionError";
import { ReportRenderError } from "@/components/ReportRenderError";
import { Box, Button } from "@chakra-ui/react";
import { useEffect } from "react";

type Props = {
  error: Error & { digest?: string };
  reset: () => void;
};

export default function ErrorPage({ error, reset }: Props) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const apiUrl = process.env.NEXT_PUBLIC_API_BASEPATH || "";
  // サーバー（page.tsx）で投げたエラーには Next.js が digest を付ける。page.tsx が投げるのは
  // API からの取得の失敗なので、接続の案内を出す。digest が無いのはブラウザでの描画中のエラーで、
  // 取得は済んでいるため接続の案内は出さない（#1276）。
  const fromServer = Boolean(error.digest);

  return (
    <main>
      {fromServer ? (
        <ApiConnectionError apiUrl={apiUrl} errorMessage={error.message} isServerSide />
      ) : (
        <ReportRenderError errorMessage={error.message} />
      )}
      <Box textAlign="center" mb={8}>
        <Button onClick={reset}>リトライする</Button>
      </Box>
    </main>
  );
}
