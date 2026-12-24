import { Box, Field, Input, Tabs, Text, VStack } from "@chakra-ui/react";
import { useRef, useState } from "react";
import type { useClusterSettings } from "../hooks/useClusterSettings";
import { type PolisImport, readPolisComments } from "../polisImport";
import { AttributeColumnsSelector } from "./AttributeColumnsSelector";
import { ClusterSettingsSection } from "./ClusterSettingsSection";

export function PolisFileTab({
  data,
  onDataChange,
  selectedAttributes,
  onAttributesChange,
  clusterSettings,
}: {
  data: PolisImport | null;
  onDataChange: (data: PolisImport | null) => void;
  selectedAttributes: string[];
  onAttributesChange: (attributes: string[]) => void;
  clusterSettings: ReturnType<typeof useClusterSettings>;
}) {
  const [error, setError] = useState<string | null>(null);
  // ファイルを続けて選び直した時に、先に選んだファイルの解析結果を捨てる
  const loadVersion = useRef(0);

  const load = async (file: File | undefined) => {
    const version = ++loadVersion.current;
    onDataChange(null);
    setError(null);
    if (!file) return;
    try {
      const imported = await readPolisComments(file);
      if (version === loadVersion.current) onDataChange(imported);
    } catch (e) {
      if (version !== loadVersion.current) return;
      setError(e instanceof Error ? e.message : "PolisのCSVを読み込めませんでした。");
    }
  };

  return (
    <Tabs.Content value="polis">
      <VStack align="stretch" gap={4}>
        <Field.Root>
          <Field.Label>コメント（comments.csv）</Field.Label>
          <Input type="file" accept=".csv,text/csv" onChange={(event) => load(event.target.files?.[0])} />
          <Field.HelperText>
            Polisのエクスポートに含まれる comments.csv
            を選んでください。Polisで除外済みのコメントは分析対象から外れます。
          </Field.HelperText>
        </Field.Root>
        {error && (
          <Text color="red.600" role="alert">
            {error}
          </Text>
        )}
        <Box aria-live="polite">
          {data && (
            <Text>
              分析対象 {data.comments.length} 件／Polisで除外済み {data.excluded} 件／本文が空欄 {data.blank} 件
            </Text>
          )}
          {data?.comments.length === 0 && <Text>分析できるコメントがありません。</Text>}
        </Box>
        {data && data.attributeColumns.length > 0 && (
          <Box>
            <AttributeColumnsSelector
              columns={data.attributeColumns}
              selectedColumn="comment-body"
              selectedAttributes={selectedAttributes}
              onAttributeChange={onAttributesChange}
            />
            <Text fontSize="sm" mt={2}>
              選んだ票数はレポートの絞り込みに使えます。レポートを公開すると、選んだ票数も公開されます。
            </Text>
          </Box>
        )}
        {data && data.comments.length > 0 && (
          <ClusterSettingsSection
            clusterLv1={clusterSettings.clusterLv1}
            clusterLv2={clusterSettings.clusterLv2}
            recommendedClusters={clusterSettings.recommendedClusters}
            autoAdjusted={clusterSettings.autoAdjusted}
            onLv1Change={clusterSettings.handleLv1Change}
            onLv2Change={clusterSettings.handleLv2Change}
          />
        )}
      </VStack>
    </Tabs.Content>
  );
}
