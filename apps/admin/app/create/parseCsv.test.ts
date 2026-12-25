import * as iconv from "iconv-lite";
import { parseCsv as parse } from "./parseCsv";
import { getBestCommentColumn } from "./utils/columnScorer";

describe("CSVの読み込み", () => {
  it.each([
    ['comment-body,age\n"unclosed,20', "引用符"],
    ["comment-body,age\na,20,extra", "列が多"],
    ["comment-body,age\na", "列が少"],
    ["comment-body,comment-body\na,b", "同じ名前"],
    ["comment-body,\na,b", "名前のない列"],
    ["comment-body,age", "データがありません"],
  ])("壊れたCSVを理由付きで拒否: %s", async (csv, reason) => {
    await expect(parse(new File([csv], "test.csv", { type: "text/csv" }))).rejects.toThrow(reason);
  });

  it.each([
    "comment-body\nfirst opinion\nsecond opinion",
    '\ufeffcomment-body,age\n"comma, and ""quotes""",20',
    'comment-body,age\r\n"multiple\nlines",20\r\nnext,30',
  ])("正常な1列・BOM・引用符・改行を受け入れる: %s", async (csv) => {
    const rows = await parse(new File([csv], "test.csv", { type: "text/csv" }));
    expect(rows.length).toBeGreaterThan(0);
    expect(rows[0]["comment-body"]).toBeTruthy();
  });
});

it("Shift_JISの日本語を変換して読み込む", async () => {
  const bytes = Uint8Array.from(
    iconv.encode("comment-body,age\n公園を増やしてほしい,20\n交通を改善してほしい,30", "shift_jis"),
  );
  const rows = await parse(new File([bytes], "shift-jis.csv", { type: "text/csv" }));
  expect(rows[0]["comment-body"]).toBe("公園を増やしてほしい");
});

describe("行の id", () => {
  const idsOf = async (csv: string) =>
    (await parse(new File([csv], "test.csv", { type: "text/csv" }))).map((row) => row.id);

  it("id 列、無ければ comment-id 列の値を使う", async () => {
    await expect(idsOf("id,comment-id,comment\na1,c1,意見1\na2,c2,意見2")).resolves.toEqual(["a1", "a2"]);
    await expect(idsOf("comment-id,comment\nc1,意見1\nc2,意見2")).resolves.toEqual(["c1", "c2"]);
  });

  it("値が空の行だけ、行番号の id で補う", async () => {
    await expect(idsOf("id,comment-id,comment\na1,c1,意見1\n,c2,意見2\n,,意見3")).resolves.toEqual([
      "a1",
      "c2",
      "csv-3",
    ]);
    await expect(idsOf("comment,age\n意見1,20\n意見2,30")).resolves.toEqual(["csv-1", "csv-2"]);
  });
});

it("空行は意見として数えない", async () => {
  const rows = await parse(new File(["comment,age\n意見1,20\n\n意見2,30\n"], "test.csv", { type: "text/csv" }));
  expect(rows.map((row) => row.comment)).toEqual(["意見1", "意見2"]);
});

it("列数が合わない行は、何件目のデータかを伝える", async () => {
  const csv = "comment,age\n意見1,20\n意見2";
  await expect(parse(new File([csv], "test.csv", { type: "text/csv" }))).rejects.toThrow("2件目");
});

it("ファイルを読み取れない時は、選び直しを案内する", async () => {
  // 選んだ後にファイルが書き換えられた・消えた時、ブラウザの FileReader は error になる
  const spy = jest.spyOn(FileReader.prototype, "readAsArrayBuffer").mockImplementation(function (this: FileReader) {
    queueMicrotask(() => this.dispatchEvent(new ProgressEvent("error")));
  });
  try {
    await expect(parse(new File(["comment\n意見"], "test.csv"))).rejects.toThrow("選択し直して");
  } finally {
    spy.mockRestore();
  }
});

describe("コメント列の自動選択", () => {
  const long = "とても長い自由記述の文章がここに入ります。";

  it.each(["コメント", "ご意見", "要望", "内容", "Feedback", "投稿", "review", "感想"])(
    "列名 %s は、もっと長い列があってもコメント列に選ぶ",
    (column) => {
      expect(getBestCommentColumn([{ 備考: long, [column]: "短い" }])).toBe(column);
    },
  );

  it("列名で決められない時は、文字数の平均が大きい列を選ぶ", () => {
    const rows = [
      { 年代: "30代", 回答: "公園を増やしてほしい" },
      { 年代: "40代", 回答: "道路を直してほしいな" },
    ];
    expect(getBestCommentColumn(rows)).toBe("回答");
    expect(getBestCommentColumn(rows.map(({ 年代, 回答 }) => ({ 回答, 年代 })))).toBe("回答");
  });

  it("候補の列名が複数ある時も、長さのばらつきが大きい自由記述の列を選ぶ", () => {
    const rows = [
      { 意見の分類: "その他の分野", 意見の本文: "はい" },
      { 意見の分類: "その他の分野", 意見の本文: "いいえ、反対です" },
    ];
    expect(getBestCommentColumn(rows)).toBe("意見の本文");
  });

  it("空欄は平均に含めず、全て空の列は選ばない", () => {
    const rows = [
      { 回答: "", 分類: "その他", 空: "" },
      { 回答: "公園を増やしてほしい", 分類: "その他", 空: "" },
    ];
    expect(getBestCommentColumn(rows)).toBe("回答");
    expect(getBestCommentColumn([{ 空: "" }])).toBeNull();
    expect(getBestCommentColumn([])).toBeNull();
  });
});
