"use client";

import { DialogBody, DialogContent, DialogFooter, DialogHeader, DialogRoot, DialogTitle } from "@/components/ui/dialog";
import { Box, Button, HStack, Text, VStack } from "@chakra-ui/react";
import { useRef, useState } from "react";
import type { createReport } from "../api/createReport";
import type { ModelOption } from "../hooks/useModelCatalog";
import { type CostBand, type CostEstimate, JPY_PER_USD, estimateCost, formatUsdRange } from "../utils/costEstimate";
import { ApiBillingGuideLink } from "./EnvironmentCheckDialog/ApiBillingGuideLink";
import { azureErrorMessage } from "./EnvironmentCheckDialog/azureErrorMessage";
import { verifyApiKey } from "./EnvironmentCheckDialog/verifyApiKey";

export type PreparedReport = {
  request: Parameters<typeof createReport>[0];
  inputLabel?: string;
  commentColumn: string;
  attributeColumns: string[];
  /** 回答の ID に重複があり、番号を振り直したか */
  idsRenumbered?: boolean;
  /** 選択中のチャット / 埋め込みモデルの単価（カタログ由来、100万トークンあたり USD）。不明なら null。 */
  pricing: { chat: ModelOption["price"]; embedding: ModelOption["price"] };
};

type CheckStatus =
  | "unchecked"
  | "checking"
  | "ok"
  | "authentication_error"
  | "insufficient_quota"
  | "rate_limit_error"
  | "unknown_error";
const checkMessages: Record<CheckStatus, string> = {
  unchecked: "未確認",
  checking: "確認中…",
  ok: "OK（表示中の設定でチャット接続確認済み）",
  authentication_error: "認証エラー：APIキーの設定・有効期限を確認してください。",
  insufficient_quota: "残高不足 / quota不足：プロバイダーの課金設定・利用上限を確認してください。",
  rate_limit_error: "rate limit：時間をおいて再度お試しください。",
  unknown_error: "不明なエラー：接続先やAPI設定を確認してください。",
};

const bandMessages: Record<CostBand, string> = {
  unknown: "単価不明のため目安を出せません",
  none: "API利用料なし（ローカル実行）",
  under_100_yen: "100円未満の見込み",
  "100_to_1000_yen": "100〜1,000円程度の見込み",
  over_1000_yen: "1,000円以上の見込み",
};

/** 費用の内訳 1 行分。単価不明は金額を出さず、課金されない構成はその旨を書く。 */
function describeSlot(slot: CostEstimate["chat"], azure: boolean): string {
  const model = azure ? "サーバー設定のモデル" : slot.model;
  if (slot.kind === "not_billed") return "課金なし";
  if (slot.kind === "unknown") return `単価不明（${model}）`;
  return `${formatUsdRange(slot.usd)}（${model}）`;
}

/** 作成前確認の費用欄。既知部分の目安と単価不明の部分を分けて表示し、0 円扱いにしない。 */
function CostEstimateSection({ prepared }: { prepared: PreparedReport }) {
  const request = prepared.request;
  const estimate = estimateCost({
    comments: request.comments,
    cluster: request.cluster,
    prompt: request.prompt,
    analysisMode: request.analysis_mode,
    llmGrouping: request.llm_grouping,
    chat: { model: request.model, price: prepared.pricing.chat, billed: request.provider !== "local" },
    embedding: {
      // 未指定なら analysis-core の既定（OpenAI では text-embedding-3-small）が使われる
      model: request.embedding_model || "既定の埋め込みモデル",
      price: prepared.pricing.embedding,
      billed: !request.is_embedded_at_local && request.provider !== "local",
    },
  });
  const azure = request.provider === "azure";
  const summary =
    estimate.chat.kind === "unknown"
      ? `${bandMessages.unknown}（${azure ? "サーバー設定のモデル" : request.model}）`
      : estimate.hasUnknown && estimate.band !== "unknown"
        ? `${bandMessages[estimate.band]}（チャット分のみ。埋め込みは単価不明）`
        : bandMessages[estimate.band];
  return (
    <Box>
      <HStack gap="6" flexWrap="wrap">
        <Text>費用：{summary}</Text>
        <Text>時間：目安なし</Text>
      </HStack>
      {estimate.band !== "none" && (
        <Text fontSize="sm" mt="1">
          内訳 チャット：{describeSlot(estimate.chat, azure)}／埋め込み：
          {describeSlot(estimate.embedding, azure && estimate.embedding.kind !== "not_billed")}
        </Text>
      )}
      <Text fontSize="sm" mt="1">
        入力の文字数と選択したモデルの参考単価から出した目安で、実際の料金を保証するものではありません（1ドル=
        {JPY_PER_USD}円で換算）。実際の請求額はOpenAI等の利用明細で確認してください。
      </Text>
    </Box>
  );
}

/**
 * 作成直前の入力内容と接続確認結果を表示し、設定への復帰または作成開始を受け付ける。
 * Azureの不明な接続エラーでは、確認すべきサーバー設定を案内する。
 */
export function CreateReportConfirmation({
  prepared,
  loading,
  onCancel,
  onConfirm,
}: {
  prepared: PreparedReport;
  loading: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [check, setCheck] = useState<CheckStatus>("unchecked");
  const [checkDetail, setCheckDetail] = useState<string | null>(null);
  const request = prepared.request;
  const nonEmptyCount = request.comments.filter((row) => typeof row.comment === "string" && row.comment.trim()).length;
  // LLM 直接グルーピングでは、API がグループ数の指定を使わない
  const usesClusterNums = request.analysis_mode !== "llm_grouping";
  const inputName =
    prepared.inputLabel ??
    (request.inputType === "file" ? "CSV" : request.inputType === "spreadsheet" ? "Spreadsheet" : request.inputType);
  const busy = loading || check === "checking";
  const checkFailed = !["unchecked", "checking", "ok"].includes(check);

  /** 表示中の設定で接続を確認し、通信失敗も確認結果として表示する。プロバイダーのエラー詳細があれば併せて示す。 */
  const verify = async () => {
    setCheck("checking");
    setCheckDetail(null);
    try {
      const response = await verifyApiKey(
        request.provider,
        request.userApiKey,
        request.model,
        request.local_llm_address,
      );
      if (response.result?.success && !response.error) setCheck("ok");
      else {
        setCheck(response.result?.error_type || "unknown_error");
        setCheckDetail(response.result?.error_detail || null);
      }
    } catch {
      setCheck("unknown_error");
    }
  };

  return (
    <DialogRoot
      open
      initialFocusEl={() => titleRef.current}
      size="lg"
      placement="center"
      scrollBehavior="inside"
      onOpenChange={({ open }) => {
        if (!open && !loading) onCancel();
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1}>
            作成前の確認
          </DialogTitle>
        </DialogHeader>
        <DialogBody overflowWrap="anywhere">
          <VStack align="stretch" gap="5">
            <Box>
              <Text fontWeight="bold">{request.question}</Text>
              <Text>入力元：{inputName}</Text>
              <Text>コメント列：{prepared.commentColumn}</Text>
              <Text>
                コメント件数：{request.comments.length.toLocaleString()}件（非空：{nonEmptyCount.toLocaleString()}件）
              </Text>
              <Text>属性列：{prepared.attributeColumns.join("、") || "なし"}</Text>
              {usesClusterNums && (
                <Text>
                  クラスタ数：第1階層 {request.cluster[0]} / 第2階層 {request.cluster[1]}
                </Text>
              )}
              <Text>
                AI：{request.provider} / {request.provider === "azure" ? "サーバー設定を使用" : request.model}
              </Text>
              <Text>並列数：{request.workers}</Text>
            </Box>
            {prepared.idsRenumbered && (
              <Box p="3" bg="blue.50" borderRadius="md">
                <Text>
                  回答のID（id・comment-id
                  列）に同じ値が複数あったため、番号を自動で振り直しました。同じIDの回答も、それぞれ別の回答として分析します。
                </Text>
              </Box>
            )}
            {usesClusterNums && nonEmptyCount < request.cluster[1] && (
              <Box role="alert" p="3" bg="orange.50" borderRadius="md">
                <Text>
                  非空コメント数が第2階層のクラスタ数を下回っています。処理中にエラーになる可能性があります。設定を戻って確認してください。
                </Text>
              </Box>
            )}
            {nonEmptyCount < request.comments.length && (
              <Text role="alert" color="orange.700">
                空のコメントが{request.comments.length - nonEmptyCount}
                件あります。コメント列と入力内容を確認してください。
              </Text>
            )}
            <Box borderWidth="1px" borderRadius="md" p="4">
              <Text fontWeight="bold">API接続チェック</Text>
              <Text as="output" display="block" aria-live="polite" mt="2">
                {check === "unknown_error" && request.provider === "azure" ? azureErrorMessage : checkMessages[check]}
                {checkFailed && checkDetail && (
                  <Text as="span" display="block" mt="1" fontSize="sm" color="font.secondary">
                    エラー詳細：{checkDetail}
                  </Text>
                )}
              </Text>
              <ApiBillingGuideLink errorType={check} />
              <Text mt="2" fontSize="sm">
                {request.provider === "azure" ? "Azureのサーバー設定済みデプロイ" : "選択したモデル"}
                へ短いチャットを送信します。API利用料がかかる場合があります。埋め込み・残高・レポート全体の動作は未確認です。
              </Text>
              {request.provider === "local" && (
                <Text mt="2" fontSize="sm">
                  接続先：{request.local_llm_address}
                </Text>
              )}
              <Button mt="3" variant="outline" onClick={verify} disabled={busy}>
                API接続を確認する
              </Button>
            </Box>
            <CostEstimateSection prepared={prepared} />
            <Text fontSize="sm">有料のAIプロバイダーでは作成する度にAPI利用料がかかります。</Text>
          </VStack>
        </DialogBody>
        <DialogFooter flexWrap="wrap">
          <Button variant="outline" onClick={onCancel} disabled={loading}>
            設定に戻る
          </Button>
          <Button onClick={onConfirm} loading={loading} disabled={busy || nonEmptyCount === 0}>
            {check === "ok"
              ? "この内容で作成を開始"
              : checkFailed
                ? "エラーを確認して作成を開始"
                : "未確認のまま作成を開始"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </DialogRoot>
  );
}
