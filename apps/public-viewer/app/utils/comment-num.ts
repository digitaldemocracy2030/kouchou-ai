import type { Result } from "@/type";

/**
 * 表示できる入力コメント数を返す。
 *
 * `comment_num` を持たない旧形式のレポートでは API が値を返さない（#1275）。
 * ほかの件数から推定すると入力件数とは別の数になる（docs/development/public-result.md）ので、
 * 0 以上の安全な整数のときだけ返し、それ以外は undefined（表示しない）とする。
 */
export function getCommentNum(result: Pick<Result, "comment_num">): number | undefined {
  const value = result.comment_num;
  return Number.isSafeInteger(value) && (value as number) >= 0 ? value : undefined;
}
