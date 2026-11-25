import type { Argument, Cluster } from "@/type";
import trees from "../../../../../test/fixtures/report-count-trees.json";
import { treemapContext } from "../../report/treemapContext";
import { buildTreemapFigure } from "../TreemapChart";

function expectedCounts(parents: number[], placements: number[]) {
  const counts = parents.map(() => 0);
  for (const placement of placements) counts[placement]++;
  for (let node = parents.length - 1; node > 0; node--) counts[parents[node]] += counts[node];
  return counts;
}

function pathFor(node: number, parents: number[]) {
  const path: number[] = [];
  for (let current = node; current >= 0; current = parents[current]) path.unshift(current);
  return path;
}

test.each(trees)("階層図と説明欄の件数が全ての絞り込み条件で一致する %#", ({ parents, placements }) => {
  const unfiltered = expectedCounts(parents, placements);
  const clusters: Cluster[] = parents.map((parent, node) => ({
    id: `cluster-${node}`,
    parent: parent >= 0 ? `cluster-${parent}` : "",
    level: pathFor(node, parents).length - 1,
    value: unfiltered[node],
    label: `cluster-${node}`,
    takeaway: "",
    density_rank_percentile: 0,
  }));
  const opinions: Argument[] = placements.map((node, index) => ({
    arg_id: `arg-${index}`,
    argument: "opinion",
    comment_id: "",
    cluster_ids: pathFor(node, parents).map((id) => `cluster-${id}`),
    x: 0,
    y: 1,
    p: 0,
  }));

  function checkCounts(expected: number[], filteredIds?: string[]) {
    for (const [node, cluster] of clusters.entries()) {
      const { data } = buildTreemapFigure(clusters, opinions, cluster.id, filteredIds);
      const values = (data.values ?? []) as number[];
      expect(values.slice(0, clusters.length)).toEqual(expected);
      expect(treemapContext(clusters, opinions, cluster.id, filteredIds).current?.count).toBe(expected[node]);
      const chartParents = (data.parents ?? []) as string[];
      const childTotal = chartParents.reduce(
        (sum, parent, index) => sum + (parent === cluster.id ? values[index] : 0),
        0,
      );
      expect(childTotal).toBe(expected[node]);
    }
  }

  checkCounts(unfiltered);
  for (let mask = 0; mask < 2 ** placements.length; mask++) {
    const included = opinions.map((_, index) => Boolean(mask & (1 << index)));
    const filtered = opinions.filter((_, index) => included[index]);
    checkCounts(
      expectedCounts(
        parents,
        placements.filter((_, index) => included[index]),
      ),
      filtered.map((opinion) => opinion.arg_id),
    );
  }
});
