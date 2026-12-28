import { Button, Field, HStack, Input, Text } from "@chakra-ui/react";
import { ChevronRightIcon } from "lucide-react";
import React, { useState } from "react";
import type { ClusterSettings } from "../types";

export function ClusterSettingsSection({
  clusterLv1,
  clusterLv2,
  recommendedClusters,
  autoAdjusted,
  onLv1Change,
  onLv2Change,
  initialValueDescription = "初期値はコメント数に基づいた推奨意見グループ数です。",
}: {
  clusterLv1: number;
  clusterLv2: number;
  recommendedClusters: ClusterSettings | null;
  autoAdjusted: boolean;
  onLv1Change: (value: number) => void;
  onLv2Change: (value: number) => void;
  initialValueDescription?: string;
}) {
  const [lv1Input, setLv1Input] = useState(clusterLv1.toString());
  const [lv2Input, setLv2Input] = useState(clusterLv2.toString());

  React.useEffect(() => {
    setLv1Input(clusterLv1.toString());
  }, [clusterLv1]);
  React.useEffect(() => {
    setLv2Input(clusterLv2.toString());
  }, [clusterLv2]);

  if (!recommendedClusters) return null;

  return (
    <Field.Root mt={4}>
      <Field.Label>意見グループ数設定</Field.Label>
      <HStack w={"100%"}>
        <Button onClick={() => onLv1Change(clusterLv1 - 1)} variant="outline">
          -
        </Button>
        <Input
          type="number"
          value={lv1Input}
          min={2}
          max={40}
          onChange={(e) => {
            setLv1Input(e.target.value);
          }}
          onBlur={(e) => {
            const v = Math.round(Number(e.target.value));
            // グループ数は整数なので丸める。変えていないときは調整もしない（読み込んだ値をそのまま保つ）
            if (!Number.isNaN(v) && v !== clusterLv1) {
              onLv1Change(v);
            }
            // 範囲に収めた結果が元の数と同じだと clusterLv1 が変わらないので、ここで入力を捨てて送る数の表示に戻す
            setLv1Input(clusterLv1.toString());
          }}
        />
        <Button onClick={() => onLv1Change(clusterLv1 + 1)} variant="outline">
          +
        </Button>
        <ChevronRightIcon width="100px" />
        <Button onClick={() => onLv2Change(clusterLv2 - 1)} variant="outline">
          -
        </Button>
        <Input
          type="number"
          value={lv2Input}
          min={2}
          max={1000}
          onChange={(e) => {
            setLv2Input(e.target.value);
          }}
          onBlur={(e) => {
            const v = Math.round(Number(e.target.value));
            if (!Number.isNaN(v) && v !== clusterLv2) {
              onLv2Change(v);
            }
            setLv2Input(clusterLv2.toString());
          }}
        />
        <Button onClick={() => onLv2Change(clusterLv2 + 1)} variant="outline">
          +
        </Button>
      </HStack>
      <Field.HelperText>階層ごとの意見グループ生成数です。{initialValueDescription}</Field.HelperText>
      {autoAdjusted && (
        <Text color="orange.500" fontSize="sm" mt={2}>
          第2階層の意見グループ数が自動調整されました。第2階層の意見グループ数は第1階層の意見グループ数の2倍以上に設定してください。
        </Text>
      )}
    </Field.Root>
  );
}
