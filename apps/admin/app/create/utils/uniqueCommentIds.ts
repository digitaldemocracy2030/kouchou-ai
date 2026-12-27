type Row = Record<string, unknown>;

const isUnique = (ids: unknown[]) => new Set(ids).size === ids.length;

/**
 * 回答の id が重複していたら、重複しない id に付け替える。
 *
 * 分析は id で回答を引くので、重複したまま送ると回答が失われる。CSV の「id」列は回答者の番号など、
 * 行ごとに異なるとは限らない値のことがあるので、利用者に直させずに続ける。
 * 重複する列は回答の区別に使えないので、重複した行だけでなく全行を付け替える。
 */
export function ensureUniqueCommentIds<T extends { id: string }>(
  comments: T[],
  /** comments と同じ並びの、読み込んだままの行 */
  rows: Row[],
  prefix: string,
): { comments: T[]; renumbered: boolean } {
  if (isUnique(comments.map((comment) => comment.id))) return { comments, renumbered: false };

  // id 列は重複していても、comment-id 列で全行を区別できるなら、そちらを使う
  const commentIds = rows.map((row) => row["comment-id"]);
  if (commentIds.every((id): id is string => typeof id === "string" && id !== "") && isUnique(commentIds)) {
    return { comments: comments.map((comment, i) => ({ ...comment, id: commentIds[i] })), renumbered: false };
  }
  return { comments: comments.map((comment, i) => ({ ...comment, id: `${prefix}-${i + 1}` })), renumbered: true };
}
