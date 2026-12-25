import { Box, Code, Heading, Text, VStack } from "@chakra-ui/react";

type ReportRenderErrorProps = {
  errorMessage?: string;
};

/**
 * ブラウザでレポートを描画している途中に起きたエラーの表示。
 *
 * API からの取得は済んでいるので、接続先や環境変数を疑わせる案内（ApiConnectionError）は出さない（#1276）。
 */
export function ReportRenderError({ errorMessage }: ReportRenderErrorProps) {
  return (
    <Box className="container" py={12}>
      <VStack maxW="800px" mx="auto" gap={6} align="stretch">
        <Heading as="h1" size="lg">
          レポートを表示できませんでした
        </Heading>

        <Box bg="orange.50" p={6} borderRadius="md" borderLeft="4px solid" borderLeftColor="orange.400">
          <Text>
            レポートのデータは取得できましたが、画面の表示中にエラーが起きました。再読み込みしても直らない場合は、レポートの公開者に、このページの
            URL と下のエラー詳細を伝えてください。
          </Text>
        </Box>

        {errorMessage && (
          <Box bg="gray.50" p={6} borderRadius="md">
            <Text fontSize="sm" color="gray.600" mb={2}>
              エラー詳細:
            </Text>
            <Code p={2} display="block" bg="gray.100" borderRadius="sm" whiteSpace="pre-wrap">
              {errorMessage}
            </Code>
          </Box>
        )}
      </VStack>
    </Box>
  );
}
