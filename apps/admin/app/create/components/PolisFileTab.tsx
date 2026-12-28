import { Box, Button, Field, Input, Tabs, Text, VStack } from "@chakra-ui/react";
import { useRef, useState } from "react";
import type { useClusterSettings } from "../hooks/useClusterSettings";
import { type PolisImport, readPolisExport } from "../polisImport";
import { AttributeColumnsSelector } from "./AttributeColumnsSelector";
import { ClusterSettingsSection } from "./ClusterSettingsSection";
import { PolisParticipantPlot } from "./PolisParticipantPlot";

type PolisFiles = Record<"comments" | "votes" | "history", File | null>;

function PolisCsvInput({
  label,
  help,
  file,
  onChange,
}: {
  label: string;
  help: string;
  file: File | null;
  onChange: (file: File | null) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <Field.Root>
      <Field.Label>{label}</Field.Label>
      <Input
        ref={input}
        type="file"
        accept=".csv,text/csv"
        onChange={(event) => onChange(event.target.files?.[0] ?? null)}
      />
      <Field.HelperText>{help}</Field.HelperText>
      {file && (
        <Button
          size="xs"
          variant="outline"
          mt={2}
          onClick={() => {
            if (input.current) input.current.value = "";
            onChange(null);
          }}
        >
          {label}を外す
        </Button>
      )}
    </Field.Root>
  );
}

export function PolisFileTab({
  data,
  onDataChange,
  selectedAttributes,
  onAttributesChange,
  clusterSettings,
  showClusterSettings = true,
}: {
  data: PolisImport | null;
  onDataChange: (data: PolisImport | null) => void;
  selectedAttributes: string[];
  onAttributesChange: (attributes: string[]) => void;
  clusterSettings: ReturnType<typeof useClusterSettings>;
  /** 意見グループ数の欄を出すか（指定が効かない分析方式では出さない） */
  showClusterSettings?: boolean;
}) {
  const [files, setFiles] = useState<PolisFiles>({ comments: null, votes: null, history: null });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showPlot, setShowPlot] = useState(false);
  // ファイルを続けて選び直した時に、先に選んだファイルの解析結果を捨てる
  const loadVersion = useRef(0);

  const selectFile = async (name: keyof PolisFiles, file: File | null) => {
    const version = ++loadVersion.current;
    const selected = { ...files, [name]: file };
    setFiles(selected);
    onDataChange(null);
    setError(null);
    setLoading(false);
    if (!selected.comments) return;
    setLoading(true);
    try {
      const imported = await readPolisExport(selected.comments, selected.votes, selected.history);
      if (version === loadVersion.current) onDataChange(imported);
    } catch (e) {
      if (version === loadVersion.current) {
        setError(e instanceof Error ? e.message : "PolisのCSVを読み込めませんでした。");
      }
    } finally {
      if (version === loadVersion.current) setLoading(false);
    }
  };

  return (
    <Tabs.Content value="polis">
      <VStack align="stretch" gap={4}>
        <PolisCsvInput
          label="コメント（comments.csv）"
          help="Polisのエクスポートに含まれる comments.csv を選んでください。Polisで除外済みのコメントは分析対象から外れます。"
          file={files.comments}
          onChange={(file) => selectFile("comments", file)}
        />
        <PolisCsvInput
          label="参加者別投票（任意、participants-votes.csv）"
          help="参加者の散布図を、Polisのグループで色分けして表示できます。"
          file={files.votes}
          onChange={(file) => selectFile("votes", file)}
        />
        <PolisCsvInput
          label="投票履歴（任意、votes.csv）"
          help="参加者の散布図で、日付をさかのぼれます。3つのCSVは、同じ会話を同じ時点で出力したものを選んでください。"
          file={files.history}
          onChange={(file) => selectFile("history", file)}
        />
        {!files.comments && (files.votes || files.history) && (
          <Text aria-live="polite">comments.csv を選ぶと、投票のCSVと合わせて読み込みます。</Text>
        )}
        {loading && <Text aria-live="polite">読み込んでいます…</Text>}
        {error && (
          <Text color="red.600" role="alert">
            {error}
          </Text>
        )}
        {data && (
          <Box>
            <Box aria-live="polite">
              <Text>
                分析対象 {data.comments.length} 件／Polisで除外済み {data.excluded} 件／本文が空欄 {data.blank} 件
              </Text>
              {data.votes && <Text>投票CSVと照合できた分析対象 {data.votes.matchedComments} 件</Text>}
              {data.votes?.source === "matrix" && <Text>Polisの参加者グループ {data.votes.groups} 個</Text>}
              {data.comments.length === 0 && <Text>分析できるコメントがありません。</Text>}
            </Box>
            {data.votes?.historyMismatch && (
              <Box as="output" display="block" mt={2}>
                投票履歴の最新票が参加者別投票と一致しないため、参加者別投票で散布図を表示します。日付と軌跡を表示するには、同じ会話を同じ時点で出力したCSVを選び直してください。
              </Box>
            )}
            {data.votes && data.comments.length > 0 && (
              <Box mt={4}>
                <Button variant="outline" aria-expanded={showPlot} onClick={() => setShowPlot(!showPlot)}>
                  {showPlot ? "参加者の散布図を閉じる" : "参加者の散布図を開く"}
                </Button>
                {showPlot && <PolisParticipantPlot votes={data.votes.participants} comments={data.comments} />}
              </Box>
            )}
            {data.attributeColumns.length > 0 && (
              <>
                <AttributeColumnsSelector
                  columns={data.attributeColumns}
                  selectedColumn="comment-body"
                  selectedAttributes={selectedAttributes}
                  onAttributeChange={onAttributesChange}
                />
                <Text fontSize="sm" mt={2}>
                  選んだ票数は元コメント単位でレポートの絞り込みに使えます。レポートを公開すると、選んだ票数も公開されます。
                </Text>
              </>
            )}
          </Box>
        )}
        {showClusterSettings && data && data.comments.length > 0 && (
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
