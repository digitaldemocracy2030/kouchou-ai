/**
 * 意見検索（#1205）で、意見の文のどこが検索語と一致したかを示すための道具（#1421）。
 *
 * 一致の規則は、絞り込み（components/report/attributeFilterUtils.ts の filterArgumentIds）と同じにする。
 * 検索語は前後の空白を除き、大文字と小文字を区別せず、部分一致で探す。
 * 規則がずれると、絞り込みには残ったのに印が無い意見や、その逆ができる。
 */

/** 文の一部。match が true の部分が、検索語と一致した箇所 */
export type SearchTextPart = { text: string; start: number; match: boolean };

/**
 * 一致した範囲を [開始, 終了) の並びで返す。一致どうしが重なるときは、前から順に重ならないように取る。
 * 検索語が空のとき、一致が無いときは空の配列を返す。
 */
export function findSearchRanges(text: string, query: string): Array<[number, number]> {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  const lower = text.toLowerCase();
  // 小文字にすると長さが変わる文字（トルコ語の İ など）があると、小文字の文での位置が元の文とずれる。
  // 違う箇所に印を付けるよりは、その文には印を付けない
  if (lower.length !== text.length) return [];
  const ranges: Array<[number, number]> = [];
  let from = 0;
  while (from <= lower.length - needle.length) {
    const at = lower.indexOf(needle, from);
    if (at === -1) break;
    ranges.push([at, at + needle.length]);
    from = at + needle.length;
  }
  return ranges;
}

/** 文を、検索語と一致した部分とそれ以外に、順番を保って分ける */
export function splitBySearch(text: string, query: string): SearchTextPart[] {
  const ranges = findSearchRanges(text, query);
  if (ranges.length === 0) return [{ text, start: 0, match: false }];
  const parts: SearchTextPart[] = [];
  let position = 0;
  for (const [start, end] of ranges) {
    if (start > position) parts.push({ text: text.slice(position, start), start: position, match: false });
    parts.push({ text: text.slice(start, end), start, match: true });
    position = end;
  }
  if (position < text.length) parts.push({ text: text.slice(position), start: position, match: false });
  return parts;
}
