import type { Argument, Cluster } from "@/type";
import { clipScatterOutlines } from "./clipScatterOutlines";
import { type Point, getClusterOutlines } from "./scatterOutlines";

function outlinesOf(groups: Record<string, Point[]>) {
  const clusters = Object.keys(groups).map((id) => ({ id, label: id }) as Cluster);
  const args = new Map(
    Object.entries(groups).map(([id, points]) => [id, points.map(([x, y]) => ({ x, y }) as Argument)] as const),
  );
  return getClusterOutlines(clusters, args);
}

const hullOf = (points: Point[]) => outlinesOf({ a: points })[0]?.hull;

function permutations<T>(items: T[]): T[][] {
  if (items.length <= 1) return [items];
  return items.flatMap((item, i) =>
    permutations([...items.slice(0, i), ...items.slice(i + 1)]).map((p) => [item, ...p]),
  );
}

const square: Point[] = [
  [0, 0],
  [2, 0],
  [2, 2],
  [0, 2],
];

it.each<[string, Point[], Point[]]>([
  ["最も左下の点が重なっている", [...square, [0, 0], [0, 0]], square],
  ["ほかの頂点が重なっている", [...square, [2, 2], [2, 0]], square],
  ["辺の上と内側に点がある", [...square, [1, 0], [1, 1]], square],
])("%sとき、並び順によらず頂点を 1 回ずつ通る輪郭になる", (_name, points, expected) => {
  for (const order of permutations(points)) expect(hullOf(order)).toEqual(expected);
});

it("小数の座標でも、並び順によらず同じ輪郭になる", () => {
  const points: Point[] = [
    [0.1, 0.1],
    [0.2, 0.2],
    [0.3, 0.3],
    [0.7, 0.7],
    [0.1, 0.1],
    [0.7, 0.1],
  ];
  const expected = hullOf(points);
  expect(expected.length).toBeGreaterThanOrEqual(3);
  for (const order of permutations(points)) expect(hullOf(order)).toEqual(expected);
});

it.each<[string, Point[]]>([
  ["全点が同じ座標", Array.from({ length: 4 }, (): Point => [1, 1])],
  [
    "異なる座標が 2 つだけ",
    [
      [0, 0],
      [0, 0],
      [1, 1],
      [1, 1],
    ],
  ],
  [
    "全点が一直線上",
    [
      [0, 0],
      [1, 1],
      [2, 2],
      [3, 3],
      [0, 0],
    ],
  ],
])("%sなら、面が無いので輪郭を作らない", (_name, points) => {
  for (const order of permutations(points)) expect(hullOf(order)).toBeUndefined();
});

it("最も左下の点が重なっていても、グループ同士の重なりを見つけて切り分ける", () => {
  // 輪郭が三角形で、最も左下の点 [1, 5] が 2 件ある。2 周した輪郭は面が打ち消し合い、重なりなしと判定されていた
  const a: Point[] = [
    [5, 4],
    [1, 5],
    [4, 5],
    [5, 2],
    [6, 6],
    [1, 5],
  ];
  const b: Point[] = [
    [6, 7],
    [7, 5],
    [4, 9],
    [7, 7],
    [5, 3],
    [8, 9],
  ];
  const { result, stats } = clipScatterOutlines(outlinesOf({ a, b }));
  expect(stats).toMatchObject({ overlaps: 1, straight: 1, remaining: 0 });
  expect(result.size).toBeGreaterThan(0);
});
