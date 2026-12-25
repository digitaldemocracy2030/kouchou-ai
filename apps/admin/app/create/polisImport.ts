import { type CsvData, parseCsv } from "./parseCsv";

const voteLabels = { agree: "賛成", disagree: "反対", pass: "パス" };
export type Vote = keyof typeof voteLabels;
type Tally = Record<Vote, number>;
type CommentVotes = Map<string, Tally>;

export type VoteEvent = { voter: string; comment: string; vote: Vote; timestamp: number };
export type ParticipantVotes = {
  ballots: Map<string, Map<string, Vote>>;
  groups: Map<string, string>;
  events: VoteEvent[];
};

export type PolisImport = {
  comments: CsvData[];
  /** Polis のモデレーションで除外済みだった件数 */
  excluded: number;
  /** 本文が空欄だった件数 */
  blank: number;
  attributeColumns: string[];
  /** 参加者別投票か投票履歴を一緒に読んだ時だけ付く */
  votes?: {
    source: "matrix" | "history";
    participants: ParticipantVotes;
    matchedComments: number;
    groups: number;
    /** 投票履歴の最新票が参加者別投票と一致せず、履歴を使わなかった */
    historyMismatch: boolean;
  };
};

const REQUIRED_COLUMNS = ["comment-id", "comment-body", "moderated", "agrees", "disagrees"];
const VOTE_COLUMNS = [
  ["agrees", voteColumn("agree")],
  ["disagrees", voteColumn("disagree")],
] as const;

function hasColumns(rows: CsvData[], columns: string[]): boolean {
  return columns.every((column) => Object.hasOwn(rows[0], column));
}

async function parseComments(file: File): Promise<{ imported: PolisImport; ids: Set<string> }> {
  const rows = await parseCsv(file);
  if (!hasColumns(rows, REQUIRED_COLUMNS)) {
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
  return { imported: { comments, excluded, blank, attributeColumns }, ids };
}

/** Polis の comments.csv から、除外済みと本文が空欄の行を外す */
export async function readPolisComments(file: File): Promise<PolisImport> {
  return (await parseComments(file)).imported;
}

function voteFromExport(value: string | null | undefined): Vote {
  switch (value?.trim()) {
    case "1":
      return "agree";
    case "-1":
      return "disagree";
    case "0":
      return "pass";
    default:
      throw new Error("投票CSVに 1、-1、0 以外の投票値があります。");
  }
}

function tallyFor(votes: CommentVotes, commentId: string): Tally {
  let tally = votes.get(commentId);
  if (!tally) {
    tally = { agree: 0, disagree: 0, pass: 0 };
    votes.set(commentId, tally);
  }
  return tally;
}

function matrixVotes(rows: CsvData[], commentIds: Set<string>) {
  const matchedIds = [...commentIds].filter((id) => Object.hasOwn(rows[0], id));
  const totals: CommentVotes = new Map(matchedIds.map((id) => [id, { agree: 0, disagree: 0, pass: 0 }]));
  const byGroup = new Map<string, CommentVotes>();
  const ballots: ParticipantVotes["ballots"] = new Map();
  const groups: ParticipantVotes["groups"] = new Map();
  for (const row of rows) {
    const participant = row.participant?.trim();
    if (!participant || ballots.has(participant)) {
      throw new Error("参加者別投票CSVの参加者IDが空欄か重複しています。");
    }
    const ballot = new Map<string, Vote>();
    ballots.set(participant, ballot);

    const group = row["group-id"]?.trim();
    let groupVotes: CommentVotes | undefined;
    if (group && group !== "-1") {
      if (!/^\d+$/.test(group)) throw new Error("参加者別投票CSVに不正なグループIDがあります。");
      groupVotes = byGroup.get(group) ?? new Map();
      byGroup.set(group, groupVotes);
      groups.set(participant, group);
    }

    for (const id of matchedIds) {
      if (!row[id]?.trim()) continue;
      const vote = voteFromExport(row[id]);
      ballot.set(id, vote);
      tallyFor(totals, id)[vote]++;
      if (groupVotes) tallyFor(groupVotes, id)[vote]++;
    }
  }
  return { totals, byGroup, ballots, groups };
}

function historyVotes(rows: CsvData[], commentIds: Set<string>) {
  const events: VoteEvent[] = [];
  for (const row of rows) {
    const comment = row["comment-id"]?.trim();
    const voter = row["voter-id"]?.trim();
    const rawTimestamp = row.timestamp?.trim();
    const timestamp = Number(rawTimestamp);
    if (!comment || !voter || !rawTimestamp || !/^\d+$/.test(rawTimestamp) || timestamp > 8.64e15) {
      throw new Error("投票履歴CSVに空のIDか不正なタイムスタンプがあります。");
    }
    if (!commentIds.has(comment)) continue;
    const vote = voteFromExport(row.vote);
    events.push({ voter, comment, vote, timestamp });
  }
  events.sort((a, b) => a.timestamp - b.timestamp);

  const latestByVoter = new Map<string, Map<string, VoteEvent>>();
  for (const event of events) {
    const ballot = latestByVoter.get(event.voter) ?? new Map<string, VoteEvent>();
    latestByVoter.set(event.voter, ballot);
    const previous = ballot.get(event.comment);
    if (previous?.timestamp === event.timestamp && previous.vote !== event.vote) {
      throw new Error("投票履歴CSVに同じ参加者・コメント・時刻で異なる投票があります。");
    }
    ballot.set(event.comment, event);
  }

  const ballots: ParticipantVotes["ballots"] = new Map();
  const totals: CommentVotes = new Map();
  for (const [voter, latest] of latestByVoter) {
    const ballot = new Map<string, Vote>();
    for (const [comment, { vote }] of latest) {
      tallyFor(totals, comment)[vote]++;
      ballot.set(comment, vote);
    }
    ballots.set(voter, ballot);
  }
  return { totals, ballots, events };
}

function coversBallots(
  ballots: ParticipantVotes["ballots"],
  other: ParticipantVotes["ballots"],
  commentIds: Set<string>,
): boolean {
  for (const [voter, ballot] of ballots) {
    const otherBallot = other.get(voter);
    for (const [comment, vote] of ballot) {
      if (commentIds.has(comment) && otherBallot?.get(comment) !== vote) return false;
    }
  }
  return true;
}

function voteColumn(vote: Vote, group?: string): string {
  return `Polis ${voteLabels[vote]}票${group === undefined ? "" : `（グループ ${group}）`}`;
}

/** comments.csv に参加者別投票・投票履歴を合わせる。票数の属性は、個別の票から数え直した値に置き換える */
export async function readPolisExport(
  commentsFile: File,
  matrixFile: File | null,
  historyFile: File | null = null,
): Promise<PolisImport> {
  const { imported, ids } = await parseComments(commentsFile);
  if (!matrixFile && !historyFile) return imported;

  let matrix: ReturnType<typeof matrixVotes> | undefined;
  if (matrixFile) {
    const rows = await parseCsv(matrixFile);
    if (!hasColumns(rows, ["participant", "group-id"])) {
      throw new Error("参加者別投票には Polis の participants-votes.csv を選んでください。");
    }
    matrix = matrixVotes(rows, ids);
  }

  let history: ReturnType<typeof historyVotes> | undefined;
  if (historyFile) {
    const rows = await parseCsv(historyFile);
    if (!hasColumns(rows, ["voter-id", "comment-id", "timestamp", "vote"])) {
      throw new Error("投票履歴には Polis の votes.csv を選んでください。");
    }
    history = historyVotes(rows, ids);
  }

  const source = matrix ?? history;
  if (!source?.totals.size || (history && history.totals.size === 0)) {
    throw new Error("コメントと投票に共通のIDがありません。同じ会話のCSVを選んでください。");
  }
  if (matrix && history && ![...history.ballots.keys()].some((voter) => matrix.ballots.has(voter))) {
    throw new Error("参加者別投票と履歴を照合できません。同じ会話のCSVを選んでください。");
  }
  const activeIds = new Set(imported.comments.map((comment) => comment.id));
  const historyMismatch = Boolean(
    matrix &&
      history &&
      (!coversBallots(matrix.ballots, history.ballots, activeIds) ||
        !coversBallots(history.ballots, matrix.ballots, activeIds)),
  );

  const { totals } = source;
  const byGroup = matrix?.byGroup ?? new Map<string, CommentVotes>();
  const matchedComments = imported.comments.filter((comment) => totals.has(comment.id)).length;
  const choices = ["agree", "disagree", "pass"] as const;
  const scopes: Array<readonly [string | undefined, CommentVotes]> = [[undefined, totals], ...byGroup];
  // 照合できないコメントに comments.csv の票数が残ると、数え方の違う値が同じ属性に混ざる
  const comments = imported.comments.map(({ id, comment: body }) => {
    const comment: CsvData = { id, comment: body };
    if (!id || !totals.has(id)) return comment;
    for (const [group, tallies] of scopes) {
      for (const vote of choices) comment[voteColumn(vote, group)] = String(tallies.get(id)?.[vote] ?? 0);
    }
    return comment;
  });

  return {
    ...imported,
    comments,
    attributeColumns: matchedComments
      ? scopes.flatMap(([group]) => choices.map((vote) => voteColumn(vote, group)))
      : [],
    votes: {
      source: matrix ? "matrix" : "history",
      participants: {
        ballots: source.ballots,
        groups: matrix?.groups ?? new Map(),
        events: historyMismatch ? [] : (history?.events ?? []),
      },
      matchedComments,
      groups: byGroup.size,
      historyMismatch,
    },
  };
}
