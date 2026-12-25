import type { Argument, Cluster } from "@/type";
import {
  clipScatterOutlines,
  containsPoint,
  inspectScatterOverlaps,
  makeScatterOutlineClipper,
} from "./clipScatterOutlines";
import { clusterColor } from "./clusterColors";
import { type ClusterOutline, type Point, makeScatterOutlineLayer } from "./scatterOutlines";

import { clipScatterOutlinesWithVoronoi } from "./clipScatterOutlinesWithVoronoi";

function rectangle(id: string, left: number, bottom: number, right: number, top: number): ClusterOutline {
  const hull: Point[] = [
    [left, bottom],
    [right, bottom],
    [right, top],
    [left, top],
  ];
  return { id, hull, points: hull };
}

it("削る側の点が重なりに無ければ、片側だけ切り取る", () => {
  const a = rectangle("a", 0, 0, 4, 4);
  const b = rectangle("b", 2, 1, 5, 3);
  const { result, stats } = clipScatterOutlines([a, b]);
  const trimmed = result.get(a.id);
  expect(trimmed).toBeDefined();
  expect(containsPoint([3, 2], trimmed ?? [])).toBe(false);
  expect(a.points.every((p) => containsPoint(p, trimmed ?? []))).toBe(true);
  expect(result.has(b.id)).toBe(false);
  expect(stats).toMatchObject({ oneSided: 1, remaining: 0, rejected: 0 });
});

it("包含されたクラスタの周りには穴を作る", () => {
  const outer = rectangle("outer", 0, 0, 4, 4);
  const inner = rectangle("inner", 1, 1, 2, 2);
  const { result, stats } = clipScatterOutlines([outer, inner]);
  const trimmed = result.get(outer.id);
  expect(trimmed).toHaveLength(2);
  expect(containsPoint([1.5, 1.5], trimmed ?? [])).toBe(false);
  expect(containsPoint([0.5, 0.5], trimmed ?? [])).toBe(true);
  expect(stats.remaining).toBe(0);
});

it("両側の点が重なりにあれば、重なりの内側だけ直線で分ける", () => {
  const a = rectangle("a", 0, 0, 4, 4);
  const b = rectangle("b", 2, 2, 6, 6);
  const { result, stats } = clipScatterOutlines([a, b]);
  expect(stats).toMatchObject({ straight: 1, remaining: 0, rejected: 0 });
  for (const outline of [a, b]) {
    const trimmed = result.get(outline.id) ?? [];
    expect(outline.points.every((p) => containsPoint(p, trimmed))).toBe(true);
  }
  for (const p of [
    [2.3, 3.2],
    [3.9, 3.6],
    [3.2, 2.7],
  ] as Point[]) {
    expect(Number(containsPoint(p, result.get("a") ?? [])) + Number(containsPoint(p, result.get("b") ?? []))).toBe(1);
  }
});

it("点を分けられない場合と辺が接するだけの場合は切り取らない", () => {
  const a = rectangle("a", 0, 0, 4, 4);
  const b = rectangle("b", 0, 0, 4, 4);
  const c = rectangle("c", 4, 0, 8, 4);
  const { result, stats } = clipScatterOutlines([a, b, c]);
  expect(result.size).toBe(0);
  expect(stats).toMatchObject({ overlaps: 1, remaining: 1, rejected: 0 });
});

it("3 クラスタの候補は入力の順序を変えても同じ順で処理し、点を保持する", () => {
  const a = rectangle("a", 0, 0, 5, 5);
  const b = rectangle("b", 2, 1, 6, 3);
  const c = rectangle("c", 3, 2, 7, 4);
  const outlines = [a, b, c];
  const clipped = clipScatterOutlines(outlines);
  expect(clipped).toEqual(clipScatterOutlines([c, a, b]));
  expect(clipped.stats.oneSided + clipped.stats.straight).toBeGreaterThan(0);
  for (const outline of outlines) {
    const rings = clipped.result.get(outline.id) ?? [outline.hull];
    expect(outline.points.every((p) => containsPoint(p, rings))).toBe(true);
  }
});

it("拡大表示の判定は元の重なりを保持し、処理後に残る組を区別する", () => {
  const a = rectangle("a", 0, 0, 4, 4);
  const b = rectangle("b", 0, 0, 4, 4);
  const c = rectangle("c", 8, 0, 12, 4);
  const d = rectangle("d", 10, 2, 14, 6);
  const { cases } = inspectScatterOverlaps([a, b, c, d]);
  expect(cases.map(({ ids, resolved }) => [ids, resolved])).toEqual([
    [["a", "b"], false],
    [["c", "d"], true],
  ]);
  expect(containsPoint([11, 3], cases[1].originalRings)).toBe(true);
  expect(containsPoint([2, 2], cases[0].remainingRings)).toBe(true);
  expect(cases[1].remainingRings).toHaveLength(0);
});

it("局所分割に渡すのは、直線で分けられなかった組の重なりにある点だけ", () => {
  const a = rectangle("a", 0, 0, 6, 6);
  const b = rectangle("b", 2, 2, 8, 8);
  a.points = [...a.points, [3, 3]];
  b.points = [...b.points, [5, 5]];
  const c = rectangle("c", 10, 0, 14, 4);
  const d = rectangle("d", 12, 2, 16, 6);
  const partition = jest.fn(() => undefined);

  const { result, stats } = makeScatterOutlineClipper(partition)([a, b, c, d]);

  expect(partition).toHaveBeenCalledTimes(1);
  expect(partition).toHaveBeenCalledWith(
    [
      [6 / 16, 6 / 16],
      [3 / 16, 3 / 16],
    ],
    [
      [2 / 16, 2 / 16],
      [5 / 16, 5 / 16],
    ],
    { minX: 2 / 16, minY: 2 / 16, maxX: 6 / 16, maxY: 6 / 16 },
  );
  expect(result.has(a.id)).toBe(false);
  expect(result.has(b.id)).toBe(false);
  expect(stats).toMatchObject({ straight: 1, remaining: 1, voronoi: 0, rejected: 1 });
});

it("交差に点が入り組んでも、局所ボロノイで全点を囲ったまま重なりを分ける", () => {
  const a = rectangle("a", 0, 0, 6, 6);
  const b = rectangle("b", 2, 2, 8, 8);
  a.points = [...a.points, [3, 3.4]];
  b.points = [...b.points, [5, 5.2]];
  const { cases, clipped } = inspectScatterOverlaps([a, b], clipScatterOutlinesWithVoronoi);
  expect(cases).toHaveLength(1);
  expect(cases[0].resolved).toBe(true);
  expect(clipped.stats).toMatchObject({ straight: 0, remaining: 0, voronoi: 1, rejected: 0, voronoiSites: 4 });
  for (const outline of [a, b]) {
    expect(outline.points.every((point) => containsPoint(point, clipped.result.get(outline.id) ?? []))).toBe(true);
  }
});

it("同じ座標に両方の所属点がある組は切り抜きを適用しない", () => {
  const a = rectangle("a", 0, 0, 4, 4);
  const b = rectangle("b", 0, 0, 4, 4);
  const { result, stats } = clipScatterOutlinesWithVoronoi([a, b]);
  expect(result.size).toBe(0);
  expect(stats).toMatchObject({ remaining: 1, voronoi: 0, rejected: 1 });
});

it("一直線上の点でセルを作れないときは輪郭を保つ", () => {
  const a = rectangle("a", 0, 0, 6, 6);
  const b = rectangle("b", 2, 2, 8, 8);
  a.points = [...a.points, [3, 3]];
  b.points = [...b.points, [5, 5]];
  const { result, stats } = clipScatterOutlinesWithVoronoi([a, b]);
  expect(result.size).toBe(0);
  expect(stats).toMatchObject({ remaining: 1, voronoi: 0, rejected: 1 });
});

/** 検証用の内外判定（偶奇則）。本体の判定に頼らず、描かれる輪郭そのものを確かめる */
function isDrawnInside([x, y]: Point, rings: Point[][]) {
  let inside = false;
  for (const ring of rings) {
    ring.forEach(([ax, ay], i) => {
      const [bx, by] = ring[(i + 1) % ring.length];
      if (ay > y !== by > y && x < ax + ((bx - ax) * (y - ay)) / (by - ay)) inside = !inside;
    });
  }
  return inside;
}

/** 点が輪郭の内側か、ごく近くの線上にあるか */
function isEnclosed(point: Point, rings: Point[][], tolerance: number) {
  const nearEdge = rings.some((ring) =>
    ring.some(([ax, ay], i) => {
      const [bx, by] = ring[(i + 1) % ring.length];
      const [dx, dy] = [bx - ax, by - ay];
      const t = Math.min(1, Math.max(0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / (dx * dx + dy * dy || 1)));
      return Math.hypot(point[0] - ax - t * dx, point[1] - ay - t * dy) <= tolerance;
    }),
  );
  return nearEdge || isDrawnInside(point, rings);
}

const cluster = (id: string): Cluster => ({
  id,
  level: 1,
  label: `label-${id}`,
  takeaway: "",
  value: 1,
  parent: "0",
  density_rank_percentile: 0,
});
const opinions = (id: string, points: Point[]) =>
  points.map(
    ([x, y], i): Argument => ({ arg_id: `${id}${i}`, argument: "", comment_id: 0, x, y, p: 0, cluster_ids: [id] }),
  );

/** 散布図に描く輪郭を、グループ名ごとの多角形に戻す */
function drawnRings({ traces, shapes }: ReturnType<typeof makeScatterOutlineLayer>) {
  const drawn = new Map<string, Point[][]>();
  for (const trace of traces as { x: number[]; y: number[]; text: string }[]) {
    drawn.set(trace.text, [trace.x.map((x, i): Point => [x, trace.y[i]])]);
  }
  for (const shape of shapes) {
    const rings = (shape.path ?? "")
      .split("Z")
      .filter((ring) => ring.trim())
      .map((ring) =>
        ring
          .split(/[ML]/)
          .slice(1)
          .map((pair) => pair.split(",").map(Number) as Point),
      );
    drawn.set(shape.name ?? "", rings);
  }
  return drawn;
}

// 座標の大きさや原点の位置によらず同じように分けられること
it.each([
  ["そのまま", 1, 0, 0],
  ["原点から離れた小さな範囲", 0.01, 100, -50],
  ["広い範囲", 500, -3000, 800],
])("入り組んだ 5 グループ（%s）でも、全意見を自分の輪郭で囲み、輪郭どうしを重ねない", (_, scale, offsetX, offsetY) => {
  // 固定した種の擬似乱数で、隣と混ざり合う点群を作る
  let seed = 7;
  const random = () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
  const centers: Point[] = [
    [0, 0],
    [3, 1],
    [1, 3],
    [4, 4],
    [6, 1],
  ];
  const groups = centers.map(([cx, cy], g) => ({
    id: `g${g}`,
    points: Array.from({ length: 30 }, (): Point => {
      const [r, angle] = [2.2 * Math.sqrt(random()), 2 * Math.PI * random()];
      return [(cx + r * Math.cos(angle)) * scale + offsetX, (cy + r * Math.sin(angle)) * scale + offsetY];
    }),
  }));
  const byCluster = new Map(groups.map(({ id, points }) => [id, opinions(id, points)]));
  const layer = makeScatterOutlineLayer(
    groups.map(({ id }) => cluster(id)),
    byCluster,
    clipScatterOutlinesWithVoronoi,
  );
  expect(layer.stats?.overlaps).toBeGreaterThan(3);
  expect(layer.stats?.voronoi).toBeGreaterThan(0);
  expect(layer.stats).toMatchObject({ remaining: 0, rejected: 0 });

  const drawn = drawnRings(layer);
  for (const { id, points } of groups) {
    const rings = drawn.get(`label-${id}`) ?? [];
    expect(points.filter((point) => !isEnclosed(point, rings, 1e-6 * scale))).toEqual([]);
  }
  const doubled: Point[] = [];
  for (let gx = 0; gx < 80; gx++) {
    for (let gy = 0; gy < 60; gy++) {
      const point: Point = [(-2.5 + gx * 0.1417) * scale + offsetX, (-2.5 + gy * 0.1531) * scale + offsetY];
      if ([...drawn.values()].filter((rings) => isDrawnInside(point, rings)).length > 1) doubled.push(point);
    }
  }
  expect(doubled).toEqual([]);
});

it("意見の無い場所だけが重なるときは、大きいグループから重なりを除く", () => {
  // 横長の帯と縦長の帯が十字に交わり、どちらの点も交わりの外にある
  const wide = rectangle("wide", 0, 4, 20, 6);
  const tall = rectangle("tall", 9, 0, 11, 10);
  for (const outlines of [
    [wide, tall],
    [tall, wide],
  ]) {
    const { result, stats } = clipScatterOutlines(outlines);
    expect([...result.keys()]).toEqual(["wide"]);
    expect(isDrawnInside([10, 5], result.get("wide") ?? [])).toBe(false);
    expect(stats).toMatchObject({ oneSided: 1, remaining: 0 });
  }
});

it("グループが 1 つ以下なら切り取らず、重なりの一覧も空になる", () => {
  for (const outlines of [[], [rectangle("a", 0, 0, 1, 1)]]) {
    const { cases, clipped } = inspectScatterOverlaps(outlines);
    expect(cases).toEqual([]);
    expect(clipped.result.size).toBe(0);
    expect(clipped.stats.overlaps).toBe(0);
  }
});

it("重なりの一覧は、面積の大きい順に並べる", () => {
  const { cases } = inspectScatterOverlaps([
    rectangle("a", 0, 0, 4, 4),
    rectangle("b", 3, 3, 7, 7),
    rectangle("c", 20, 0, 24, 4),
    rectangle("d", 21, 1, 25, 5),
  ]);
  expect(cases.map(({ ids }) => ids)).toEqual([
    ["c", "d"],
    ["a", "b"],
  ]);
});

describe("makeScatterOutlineLayer", () => {
  const square: Point[] = [
    [2, 2],
    [0, 0],
    [1, 1],
    [2, 0],
    [1, 0],
    [0, 2],
  ];
  const clusters = ["few", "none", "line", "square", "triangle"].map(cluster);
  const byCluster = new Map([
    [
      "few",
      opinions("few", [
        [0, 0],
        [1, 1],
      ]),
    ],
    [
      "line",
      opinions("line", [
        [0, 0],
        [1, 1],
        [2, 2],
        [3, 3],
      ]),
    ],
    ["square", opinions("square", square)],
    [
      "triangle",
      opinions("triangle", [
        [10, 0],
        [12, 0],
        [11, 3],
      ]),
    ],
  ]);

  it("面を作れるグループにだけ、内側や辺の途中の点を除いた閉じた輪郭を描く", () => {
    const { traces, shapes, stats } = makeScatterOutlineLayer(clusters, byCluster);
    const drawn = (traces as { x: number[]; y: number[]; text: string; fill: string }[]).map((trace) => ({
      text: trace.text,
      points: trace.x.map((x, i) => [x, trace.y[i]]),
    }));
    expect(drawn.map(({ text }) => text)).toEqual(["label-square", "label-triangle"]);
    const [outline] = drawn;
    expect(outline.points.at(-1)).toEqual(outline.points[0]);
    expect(outline.points.slice(0, -1).sort()).toEqual([
      [0, 0],
      [0, 2],
      [2, 0],
      [2, 2],
    ]);
    expect(shapes).toEqual([]);
    expect(stats).toBeUndefined();
  });

  it("輪郭の色は、輪郭を描けないグループがあっても点の色とずれない", () => {
    const { traces } = makeScatterOutlineLayer(clusters, byCluster);
    const colors = (traces as { line: { color: string } }[]).map((trace) => trace.line.color);
    expect(colors).toEqual([clusterColor(3), clusterColor(4)]);
  });

  it("表示するグループを指定すると、ほかのグループの輪郭を描かない", () => {
    const { traces } = makeScatterOutlineLayer(clusters, byCluster, undefined, ["triangle", "none"]);
    expect((traces as { text: string }[]).map((trace) => trace.text)).toEqual(["label-triangle"]);
  });

  it("切り抜いた輪郭は、穴を塗らない 1 つの図形として、点の後ろにグループの色で描く", () => {
    const nested = new Map([
      [
        "square",
        opinions("square", [
          [0, 0],
          [9, 0],
          [9, 9],
          [0, 9],
        ]),
      ],
      [
        "triangle",
        opinions("triangle", [
          [3, 3],
          [5, 3],
          [4, 5],
        ]),
      ],
    ]);
    const layer = makeScatterOutlineLayer(clusters, nested, clipScatterOutlines);
    expect(layer.shapes).toHaveLength(1);
    expect(layer.shapes[0]).toMatchObject({
      type: "path",
      xref: "x",
      yref: "y",
      fillrule: "evenodd",
      layer: "below",
      line: { color: clusterColor(3) },
    });
    // SVG のパスとして、輪ごとに M で始まり Z で閉じる（外周と穴の 2 つ）
    expect(layer.shapes[0].path).toMatch(/^(M [^MLZ]+(L [^MLZ]+){2,}Z ?){2}$/);
    const outer = drawnRings(layer).get("label-square") ?? [];
    expect(isDrawnInside([1, 1], outer)).toBe(true);
    expect(isDrawnInside([4, 4], outer)).toBe(false);
    expect((layer.traces as { text: string }[]).map((trace) => trace.text)).toEqual(["label-triangle"]);
  });
});
