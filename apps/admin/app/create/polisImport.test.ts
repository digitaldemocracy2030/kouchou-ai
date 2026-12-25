import { readPolisComments, readPolisExport } from "./polisImport";
import { projectParticipants } from "./polisProjection";

const header = "comment-id,author-id,agrees,disagrees,moderated,comment-body\n";

function csv(text: string) {
  return new File([text], "comments.csv", { type: "text/csv" });
}

it("除外済みと空欄の行だけを外し、賛否の件数を属性にする", async () => {
  const result = await readPolisComments(
    csv(
      `${header}001,100,12,4,1,公開する意見\n2,200,0,0,-1,除外済み\n3,300,0,0,0,"未審査の意見、\n改行あり"\n4,100,0,0,1,  `,
    ),
  );
  expect(result).toEqual({
    excluded: 1,
    blank: 1,
    attributeColumns: ["Polis 賛成票", "Polis 反対票"],
    comments: [
      { id: "001", comment: "公開する意見", "Polis 賛成票": "12", "Polis 反対票": "4" },
      { id: "3", comment: "未審査の意見、\n改行あり", "Polis 賛成票": "0", "Polis 反対票": "0" },
    ],
  });
});

it("すべて除外済みなら、分析対象と属性の候補を空にする", async () => {
  expect(await readPolisComments(csv(`${header}1,100,1,0,-1,除外済み`))).toEqual({
    comments: [],
    excluded: 1,
    blank: 0,
    attributeColumns: [],
  });
});

it.each([
  ["Polis の comments.csv ではない", "id,comment\n1,意見", "comments.csv を選んでください"],
  ["コメントIDが重複する", `${header}1,1,0,0,1,意見A\n1,1,0,0,1,意見B`, "重複のない整数"],
  ["moderated が想定外の値", `${header}1,1,0,0,2,意見`, "-1、0、1 以外"],
  ["投票数が整数でない", `${header}1,1,x,0,1,意見`, "不正な投票数"],
])("%s CSVは取り込まない", async (_, text, message) => {
  await expect(readPolisComments(csv(text))).rejects.toThrow(message);
});

function voteCsv(name: string, text: string) {
  return new File([text], name, { type: "text/csv" });
}

const comments = voteCsv(
  "comments.csv",
  "comment-id,author-id,agrees,disagrees,moderated,comment-body\n" +
    "001,100,12,4,1,公開する意見\n" +
    "2,200,0,0,-1,除外済み\n" +
    "3,300,0,0,0,未審査の意見\n" +
    "4,100,0,0,1,  ",
);

it("パスと未投票を区別し、グループ別の票数は属性にしない。投票行列にないコメントの票数は空欄にする", async () => {
  const votes = voteCsv("participants-votes.csv", "participant,group-id,001,2\n100,0,1,1\n200,1,0,\n300,,-1,\n400,1,,");
  const result = await readPolisExport(comments, votes);
  expect(result.votes).toMatchObject({ source: "matrix", matchedComments: 1, groups: 2 });
  expect(result.votes?.participants.groups.get("100")).toBe("0");
  expect(result.attributeColumns).toEqual(["Polis 賛成票", "Polis 反対票", "Polis パス票"]);
  expect(result.comments).toEqual([
    {
      id: "001",
      comment: "公開する意見",
      "Polis 賛成票": "1",
      "Polis 反対票": "1",
      "Polis パス票": "1",
    },
    { id: "3", comment: "未審査の意見" },
  ]);
});

it("投票履歴が時刻順でなくても参加者ごとの最新票だけを集計する", async () => {
  const votes = voteCsv(
    "votes.csv",
    "timestamp,comment-id,voter-id,vote\n20,001,12,-1\n10,001,12,1\n15,001,13,0\n20,2,12,1",
  );
  const result = await readPolisExport(comments, null, votes);
  expect(result.votes).toMatchObject({ source: "history", matchedComments: 1, groups: 0 });
  expect(result.comments[0]).toMatchObject({
    "Polis 賛成票": "0",
    "Polis 反対票": "1",
    "Polis パス票": "1",
  });
});

const matrix = voteCsv("participants-votes.csv", "participant,group-id,001,2\n100,0,1,1\n200,1,-1,");

it.each([
  ["参加者の票が欠ける", "20,001,100,1"],
  ["コメントへの票が増える", "20,001,100,1\n20,001,200,-1\n20,3,100,0"],
  ["全体の賛否件数が同じでも投票した参加者が異なる", "20,001,100,-1\n20,001,200,1"],
])("投票履歴と参加者別投票で%s場合は、参加者別投票の散布図を表示する", async (_, votes) => {
  const history = voteCsv("votes.csv", `timestamp,comment-id,voter-id,vote\n${votes}`);
  const result = await readPolisExport(comments, matrix, history);
  if (!result.votes) throw new Error("参加者の投票が読み込まれていません。");

  const projection = projectParticipants(result.votes.participants, ["001", "3"]);
  expect(projection.pointsAt()).toEqual([
    expect.objectContaining({ voter: "100", group: "0", agree: 1, disagree: 0 }),
    expect.objectContaining({ voter: "200", group: "1", agree: 0, disagree: 1 }),
  ]);
  expect(result.votes.historyMismatch).toBe(true);
  expect(result.comments[0]).toMatchObject({ "Polis 賛成票": "1", "Polis 反対票": "1" });
  expect(projection.start).toBeUndefined();
  expect(projection.trailFor("100")).toEqual([]);
});

it("分析対象の最新票が一致すれば、投票し直した履歴も表示できる", async () => {
  const history = voteCsv(
    "votes.csv",
    "timestamp,comment-id,voter-id,vote\n20,001,100,1\n20,001,200,-1\n10,001,100,0\n10,2,300,-1",
  );
  const result = await readPolisExport(comments, matrix, history);
  if (!result.votes) throw new Error("参加者の投票が読み込まれていません。");

  expect(result.votes.historyMismatch).toBe(false);
  const projection = projectParticipants(result.votes.participants, ["001", "3"]);
  expect(projection.pointsAt(10)).toEqual([expect.objectContaining({ voter: "100", pass: 1 })]);
  expect(projection.trailFor("100")).toHaveLength(2);
});

it("照合できない投票CSVをそのまま取り込まない", async () => {
  const votes = voteCsv("participants-votes.csv", "participant,group-id,999\n10,0,1");
  await expect(readPolisExport(comments, votes)).rejects.toThrow("共通のIDがありません");
});

it("除外済みのコメントにしか票が無い投票CSVは取り込まない", async () => {
  const votes = voteCsv("participants-votes.csv", "participant,group-id,2\n100,0,1");
  const history = voteCsv("votes.csv", "timestamp,comment-id,voter-id,vote\n20,2,100,1");
  await expect(readPolisExport(comments, votes)).rejects.toThrow("共通のIDがありません");
  await expect(readPolisExport(comments, null, history)).rejects.toThrow("共通のIDがありません");
  await expect(readPolisExport(comments, matrix, history)).rejects.toThrow("共通のIDがありません");
});

it("分析対象のコメントが無い時は、投票CSVのせいにせず空の結果を返す", async () => {
  const excluded = csv(`${header}1,100,1,0,-1,除外済み`);
  const votes = voteCsv("participants-votes.csv", "participant,group-id,1\n100,0,1");
  expect(await readPolisExport(excluded, votes)).toMatchObject({ comments: [], excluded: 1, attributeColumns: [] });
});

it("最新のタイムスタンプが同じで投票が異なるときはエラーにする", async () => {
  const votes = voteCsv("votes.csv", "timestamp,comment-id,voter-id,vote\n20,001,12,-1\n20,001,12,1");
  await expect(readPolisExport(comments, null, votes)).rejects.toThrow("同じ参加者・コメント・時刻で異なる投票");
});
