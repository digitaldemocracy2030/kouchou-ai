import type { Argument, Cluster } from "@/type";
import type { Data, Layout } from "plotly.js";
import { clusterColor } from "./clusterColors";

export type Point = [number, number];
export type ClusterOutline = { id: string; hull: Point[]; points: Point[] };
export type OutlineClipper = (outlines: ClusterOutline[]) => {
  result: Map<string, Point[][]>;
  stats: {
    overlaps: number;
    oneSided: number;
    straight: number;
    remaining: number;
    rejected: number;
    voronoi: number;
    voronoiSites: number;
    voronoiMaxSites: number;
  };
};

export function getClusterOutlines(clusters: Cluster[], argumentsByCluster: ReadonlyMap<string, Argument[]>) {
  return clusters.flatMap((cluster, index) => {
    const args = argumentsByCluster.get(cluster.id);
    if (!args || args.length < 3) return [];
    const points: Point[] = args.map(({ x, y }) => [x, y]);
    const hull = convexHull(points);
    return hull.length < 3 ? [] : [{ id: cluster.id, label: cluster.label, index, hull, points }];
  });
}

export function outlinePath(rings: Point[][]) {
  return rings.map((ring) => [...ring.map(([x, y], i) => `${i === 0 ? "M" : "L"} ${x},${y}`), "Z"].join(" ")).join(" ");
}

export function makeScatterOutlineLayer(
  clusters: Cluster[],
  argumentsByCluster: ReadonlyMap<string, Argument[]>,
  clipper?: OutlineClipper,
  shownClusters?: readonly string[],
) {
  const outlines = getClusterOutlines(clusters, argumentsByCluster);
  const clipped = clipper?.(outlines);
  const traces: Data[] = [];
  const shapes: NonNullable<Layout["shapes"]> = [];

  for (const { id, label, index, hull } of outlines) {
    if (shownClusters && !shownClusters.includes(id)) continue;
    const color = clusterColor(index);
    const rings = clipped?.result.get(id);
    if (rings) {
      // evenodd は外周・飛び地・穴を一つのパスで扱える。
      shapes.push({
        type: "path",
        path: outlinePath(rings),
        xref: "x",
        yref: "y",
        fillrule: "evenodd",
        fillcolor: `${color}33`,
        line: { color, width: 1.5 },
        layer: "below",
        name: label,
      });
      continue;
    }
    traces.push({
      x: [...hull.map((p) => p[0]), hull[0][0]],
      y: [...hull.map((p) => p[1]), hull[0][1]],
      mode: "lines",
      fill: "toself",
      fillcolor: `${color}33`,
      line: { color, width: 1.5 },
      type: "scatter",
      hoveron: "fills",
      hoverinfo: "text",
      text: label,
      hoverlabel: { bgcolor: color, bordercolor: color, font: { color: "white", size: 13 } },
      showlegend: false,
    });
  }
  return { traces, shapes, stats: clipped?.stats };
}

/**
 * 凸包計算（Monotone chain アルゴリズム）
 *
 * 座標順に並べて重複を除いてから計算するので、入力の並び順によらず同じ頂点を 1 回ずつ返す。
 * 全点が同じ座標なら 1 点、一直線上なら両端の 2 点になる。
 */
function convexHull(points: Point[]): Point[] {
  const sorted = [...points]
    .sort((a, b) => a[0] - b[0] || a[1] - b[1])
    .filter((p, i, all) => i === 0 || p[0] !== all[i - 1][0] || p[1] !== all[i - 1][1]);
  if (sorted.length < 3) return sorted;

  // 端から端までの片側の境界。左へ曲がらない（一直線上を含む）途中の点は捨てる
  const halfHull = (ordered: Point[]) => {
    const chain: Point[] = [];
    for (const p of ordered) {
      while (chain.length >= 2) {
        const [a, b] = chain.slice(-2);
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0) break;
        chain.pop();
      }
      chain.push(p);
    }
    return chain.slice(0, -1); // 終点はもう片側の始点と同じ
  };
  return [...halfHull(sorted), ...halfHull(sorted.reverse())];
}
