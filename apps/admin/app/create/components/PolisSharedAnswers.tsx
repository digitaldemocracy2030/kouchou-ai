import { Alert, Box, Heading, Table, Text } from "@chakra-ui/react";
import { FEW_SHARED, type neighborsWithSharedAnswers } from "../polisOverlap";

/** 選んだ参加者と近い人が、同じコメントにどれだけ回答しているかの表 */
export function PolisSharedAnswers({ nearby }: { nearby: ReturnType<typeof neighborsWithSharedAnswers> }) {
  const { neighbors, tied } = nearby;
  const none = neighbors.filter(({ shared }) => shared === 0).length;
  const few = neighbors.filter(({ shared }) => shared < FEW_SHARED).length;
  return (
    <Box>
      <Heading size="sm">散布図で近い{neighbors.length}人との共通回答</Heading>
      <Text fontSize="sm" color="fg.muted">
        共通回答は、2人とも投票したコメントの数です。パスも回答に数えます。散布図では近い人を大きく表示し、共通回答が
        {FEW_SHARED}件未満の人は中を白くしています。
      </Text>
      {few > 0 && (
        <Alert.Root status="warning" mt={2}>
          <Alert.Indicator />
          <Alert.Title>
            {neighbors.length}人のうち{few}人は、共通回答が{FEW_SHARED}件未満です
            {none > 0 && `（うち${none}人は0件）`}。位置の近さだけで、意見が近いと判断しないでください。
          </Alert.Title>
        </Alert.Root>
      )}
      <Table.ScrollArea mt={2}>
        <Table.Root size="sm" aria-label="近い参加者との共通回答">
          <Table.Header>
            <Table.Row>
              <Table.ColumnHeader>参加者</Table.ColumnHeader>
              <Table.ColumnHeader textAlign="end">共通回答</Table.ColumnHeader>
              <Table.ColumnHeader textAlign="end">一致</Table.ColumnHeader>
              <Table.ColumnHeader textAlign="end">逆</Table.ColumnHeader>
              <Table.ColumnHeader textAlign="end">パスを含む</Table.ColumnHeader>
            </Table.Row>
          </Table.Header>
          <Table.Body>
            {neighbors.map(({ point, shared, same, opposite, pass }) => (
              <Table.Row key={point.voter}>
                <Table.Cell>{point.voter}</Table.Cell>
                <Table.Cell textAlign="end" whiteSpace="nowrap">
                  {shared}
                  {shared < FEW_SHARED && (shared === 0 ? "（なし）" : "（少ない）")}
                </Table.Cell>
                <Table.Cell textAlign="end">{same}</Table.Cell>
                <Table.Cell textAlign="end">{opposite}</Table.Cell>
                <Table.Cell textAlign="end">{pass}</Table.Cell>
              </Table.Row>
            ))}
          </Table.Body>
        </Table.Root>
      </Table.ScrollArea>
      {tied > 0 && (
        <Text fontSize="sm" color="fg.muted" mt={2}>
          表の最後の人と同じ距離の参加者が、ほかに{tied}人います。
        </Text>
      )}
    </Box>
  );
}
