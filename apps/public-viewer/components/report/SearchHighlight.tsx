import { splitBySearch } from "@/lib/searchHighlight";
import { Mark } from "@chakra-ui/react";

/**
 * 意見の文を表示し、検索語と一致した箇所に印を付ける（#1421）。
 * 検索していないとき、一致が無いときは、文をそのまま表示する。
 */
export function SearchHighlight({ text, query }: { text: string; query?: string }) {
  if (!query?.trim()) return <>{text}</>;
  const parts = splitBySearch(text, query);
  if (parts.every((part) => !part.match)) return <>{text}</>;
  return (
    <>
      {parts.map((part) =>
        part.match ? (
          <Mark key={part.start} bg="yellow.200" color="inherit" borderRadius="sm" px="0.5">
            {part.text}
          </Mark>
        ) : (
          part.text
        ),
      )}
    </>
  );
}
