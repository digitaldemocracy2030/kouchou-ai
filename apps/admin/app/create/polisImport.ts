import { type CsvData, parseCsv } from "./parseCsv";

export type PolisImport = {
  comments: CsvData[];
  /** Polis のモデレーションで除外済みだった件数 */
  excluded: number;
  /** 本文が空欄だった件数 */
  blank: number;
  attributeColumns: string[];
};

const REQUIRED_COLUMNS = ["comment-id", "comment-body", "moderated", "agrees", "disagrees"];
const VOTE_COLUMNS = [
  ["agrees", "Polis 賛成票"],
  ["disagrees", "Polis 反対票"],
] as const;

/** Polis の comments.csv から、除外済みと本文が空欄の行を外す */
export async function readPolisComments(file: File): Promise<PolisImport> {
  const rows = await parseCsv(file);
  if (!REQUIRED_COLUMNS.every((column) => Object.hasOwn(rows[0], column))) {
    throw new Error("Polisの comments.csv を選んでください。");
  }

  const comments: CsvData[] = [];
  const ids = new Set<string>();
  let excluded = 0;
  let blank = 0;
  for (const row of rows) {
    const id = row["comment-id"]?.trim();
    if (!id || !/^\d+$/.test(id) || ids.has(id)) {
      throw new Error("comments.csv のコメントIDは重複のない整数である必要があります。");
    }
    ids.add(id);

    const moderation = row.moderated?.trim();
    if (moderation === "-1") {
      excluded++;
      continue;
    }
    if (moderation !== "0" && moderation !== "1") {
      throw new Error("comments.csv の moderated に -1、0、1 以外の値があります。");
    }

    const body = row["comment-body"] ?? "";
    if (!body.trim()) {
      blank++;
      continue;
    }

    const comment: CsvData = { id, comment: body };
    for (const [column, label] of VOTE_COLUMNS) {
      const count = row[column]?.trim();
      if (!count) continue;
      if (!/^\d+$/.test(count)) throw new Error("comments.csv に不正な投票数があります。");
      comment[label] = count;
    }
    comments.push(comment);
  }

  const attributeColumns = VOTE_COLUMNS.map(([, label]) => label).filter((label) =>
    comments.some((comment) => comment[label] !== undefined),
  );
  return { comments, excluded, blank, attributeColumns };
}
