import { ensureUniqueCommentIds } from "./uniqueCommentIds";

const resolve = (rows: { id: string; [key: string]: string }[]) =>
  ensureUniqueCommentIds(
    rows.map(({ id }, i) => ({ id, comment: `意見${i + 1}` })),
    rows,
    "csv",
  );

it("重複がなければ、元の id をそのまま使う", () => {
  const { comments, renumbered } = resolve([{ id: "001" }, { id: "1" }]);
  expect(comments.map((c) => c.id)).toEqual(["001", "1"]);
  expect(renumbered).toBe(false);
});

it("重複があれば、行を減らさずに全行の番号を振り直す", () => {
  const { comments, renumbered } = resolve([{ id: "7" }, { id: "7" }, { id: "csv-1" }]);
  expect(comments).toEqual([
    { id: "csv-1", comment: "意見1" },
    { id: "csv-2", comment: "意見2" },
    { id: "csv-3", comment: "意見3" },
  ]);
  expect(renumbered).toBe(true);
});

it("id が重複していても comment-id で区別できるなら、comment-id を使う", () => {
  const { comments, renumbered } = resolve([
    { id: "7", "comment-id": "c1" },
    { id: "7", "comment-id": "c2" },
  ]);
  expect(comments.map((c) => c.id)).toEqual(["c1", "c2"]);
  expect(renumbered).toBe(false);
});

it.each([
  ["空欄がある", ["c1", ""]],
  ["重複がある", ["c1", "c1"]],
])("comment-id にも%sなら、番号を振り直す", (_, ids) => {
  const { comments, renumbered } = resolve(ids.map((id) => ({ id: "7", "comment-id": id })));
  expect(comments.map((c) => c.id)).toEqual(["csv-1", "csv-2"]);
  expect(renumbered).toBe(true);
});
