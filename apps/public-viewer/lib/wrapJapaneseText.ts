import { findSearchRanges } from "./searchHighlight";

// Minimal Japanese line-breaking rules for plain text rendered inside Plotly SVG.
const opening = new Set(Array.from("（［｛〈《「『【〔([{“‘"));
const closing = new Set(
  Array.from("、。，．？！：；）］｝〉》」』】〕)]}!?.,:;ー々ぁぃぅぇぉっゃゅょァィゥェォッャュョヵヶ”’"),
);
const segmenter = new Intl.Segmenter("ja", { granularity: "grapheme" });

const escapeHtml = (text: string) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

/**
 * 1 行ぶんの文を escape し、検索語と一致した範囲を太字にする。
 * 範囲は段落の先頭からの位置なので、行が段落のどこから始まるか（lineStart）を受け取る。
 * 行ごとに閉じるので、太字のタグが改行をまたがない。
 */
function highlightLine(line: string, lineStart: number, ranges: ReadonlyArray<readonly [number, number]>): string {
  if (ranges.length === 0) return escapeHtml(line);
  const lineEnd = lineStart + line.length;
  let html = "";
  let position = lineStart;
  for (const [start, end] of ranges) {
    if (end <= lineStart) continue;
    if (start >= lineEnd) break;
    const from = Math.max(start, lineStart);
    const to = Math.min(end, lineEnd);
    html += `${escapeHtml(line.slice(position - lineStart, from - lineStart))}<b>${escapeHtml(line.slice(from - lineStart, to - lineStart))}</b>`;
    position = to;
  }
  return html + escapeHtml(line.slice(position - lineStart));
}

/**
 * 文を width 文字ごとに折り返し、Plotly が読める形（改行は <br />、& < > は escape 済み）にして返す。
 * highlight を渡すと、意見検索と同じ規則で一致した箇所を <b> で囲む（#1421）。
 */
export function wrapJapaneseText(text: string, width = 30, highlight = ""): string {
  const limit = Number.isFinite(width) ? Math.max(1, Math.floor(width)) : 30;
  return text
    .split(/\r?\n/)
    .map((paragraph) => {
      const ranges = findSearchRanges(paragraph, highlight);
      const chars = Array.from(segmenter.segment(paragraph), (part) => part.segment);
      const lines: string[] = [];
      let start = 0;
      while (start < chars.length) {
        let end = Math.min(start + limit, chars.length);
        if (end < chars.length) {
          while (end > start && (opening.has(chars[end - 1]) || closing.has(chars[end]))) end--;
          // A run of punctuation may exceed the target width; never split a grapheme.
          if (end === start) {
            end = Math.min(start + limit, chars.length);
            while (end < chars.length && (opening.has(chars[end - 1]) || closing.has(chars[end]))) end++;
          }
        }
        lines.push(chars.slice(start, end).join(""));
        start = end;
      }
      // lines は段落を前から切れ目なく分けたものなので、長さを足していけば各行の開始位置になる
      let lineStart = 0;
      return lines
        .map((line) => {
          const html = highlightLine(line, lineStart, ranges);
          lineStart += line.length;
          return html;
        })
        .join("<br />");
    })
    .join("<br />");
}
