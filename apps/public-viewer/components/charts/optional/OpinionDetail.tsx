import { useMessages } from "@/lib/i18n/LanguageContext";
import type { Argument, Result } from "@/type";
import { Box, Button, Link, Text } from "@chakra-ui/react";

export function OpinionDetail({
  opinion,
  result,
  onClose,
}: { opinion: Argument; result: Result; onClose: () => void }) {
  const messages = useMessages();
  const comment = result.config.enable_original_comments ? result.comments?.[opinion.comment_id]?.comment : undefined;
  const source = result.config.enable_source_link && /^https?:\/\//i.test(opinion.url ?? "") ? opinion.url : undefined;
  return (
    <Box borderWidth="1px" bg="white" borderRadius="md" p={3} overflowY="auto" maxH="40%" flexShrink={0}>
      <Button size="xs" variant="outline" onClick={onClose} float="right" ml={2}>
        {messages.close}
      </Button>
      <Text whiteSpace="pre-wrap" overflowWrap="anywhere">
        {opinion.argument}
      </Text>
      {comment && (
        <Text mt={2} fontSize="sm" whiteSpace="pre-wrap" overflowWrap="anywhere">
          {messages.originalCommentLabel} · {comment}
        </Text>
      )}
      {source && (
        <Link color="blue.700" href={source} target="_blank" rel="noopener noreferrer">
          {messages.sourceLink}
        </Link>
      )}
    </Box>
  );
}
