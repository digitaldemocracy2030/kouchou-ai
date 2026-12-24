import { readPolisComments } from "./polisImport";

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
