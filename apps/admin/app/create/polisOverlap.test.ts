import type { Vote } from "./polisImport";
import { compareBallots, neighborsWithSharedAnswers, summarizeSharedAnswers } from "./polisOverlap";
import type { ParticipantPoint } from "./polisProjection";

const point = (voter: string, x: number, y = 0): ParticipantPoint => ({ voter, x, y, agree: 0, disagree: 0, pass: 0 });
const ballot = (votes: Record<string, Vote>) => new Map(Object.entries(votes));

it("2人とも投票したコメントだけを、一致・逆・パスを含むに分けて数える", () => {
  const a = ballot({ a: "agree", b: "disagree", c: "agree", d: "pass", e: "agree", f: "pass" });
  const b = ballot({ a: "agree", b: "disagree", c: "disagree", d: "pass", e: "pass", g: "agree" });
  expect(compareBallots(a, b)).toEqual({ shared: 5, same: 2, opposite: 1, pass: 2 });
  expect(compareBallots(b, a)).toEqual({ shared: 5, same: 2, opposite: 1, pass: 2 });
});

it("本人を除いて近い順に10人を選び、同じ距離で入りきらない人数を返す", () => {
  const from = point("me", 0);
  const far = point("far", 9);
  const stacked = Array.from({ length: 11 }, (_, i) => point(`s${i}`, 1));
  const { neighbors, tied } = neighborsWithSharedAnswers([far, from, ...stacked, point("near", 0.5)], new Map(), from);
  expect(neighbors.map(({ point }) => point.voter)).toEqual(["near", ...stacked.slice(0, 9).map(({ voter }) => voter)]);
  expect(tied).toBe(2);
  expect(neighborsWithSharedAnswers([from], new Map(), from)).toEqual({ neighbors: [], tied: 0 });
});

it("近くに見えても共通回答が無い組と少ない組を数える", () => {
  const points = [point("1", 0), point("2", 0), point("3", 1)];
  const five: Record<string, Vote> = { a: "agree", b: "agree", c: "agree", d: "agree", e: "agree" };
  const ballots = new Map([
    ["1", ballot(five)],
    ["2", ballot({ z: "agree" })],
    ["3", ballot({ ...five, z: "agree" })],
  ]);
  // 1-2 は 0 件、1-3 は 5 件、2-3 は 1 件。それぞれ両側から数える
  expect(summarizeSharedAnswers(points, ballots)).toEqual({ pairs: 6, none: 2, few: 4 });
});
