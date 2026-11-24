import { useMessages } from "@/lib/i18n/LanguageContext";
import type { Argument, Cluster, Result } from "@/type";
import { Box, Button, Grid, HStack, Text } from "@chakra-ui/react";
import { useMemo, useState } from "react";
import { OpinionDetail } from "./OpinionDetail";

const PAGE_SIZE = 8;
const ROOT = { id: "", page: 0 };
const GRID_SLOTS = ["nw", "n", "ne", "w", "center", "e", "sw", "s", "se"];

type Cell = { kind: "cluster"; cluster: Cluster; count?: number } | { kind: "opinion"; opinion: Argument };

export function MandalartChart({ result, filteredIds }: { result: Result; filteredIds?: string[] }) {
  const messages = useMessages();
  const labels = messages.optionalViews;
  const [trail, setTrail] = useState([ROOT]);
  const location = trail.at(-1) ?? ROOT;
  const [opinionId, setOpinionId] = useState<string>();
  const { clusters, arguments: opinions } = result;
  const tree = useMemo(() => {
    const byId = new Map(clusters.map((cluster) => [cluster.id, cluster]));
    const children = new Map<string, Cluster[]>();
    const counts = new Map<string, number>();
    const byCluster = new Map<string, Argument[]>();
    const byOpinionId = new Map<string, Argument>();
    const allowed = filteredIds && new Set(filteredIds);
    for (const cluster of clusters) {
      if (cluster.level === 0) continue;
      const parent = byId.get(cluster.parent);
      const parentId = parent && parent.level > 0 && parent.level < cluster.level ? parent.id : "";
      const siblings = children.get(parentId) ?? [];
      siblings.push(cluster);
      children.set(parentId, siblings);
    }
    for (const opinion of opinions) {
      if (allowed && !allowed.has(opinion.arg_id)) continue;
      byOpinionId.set(opinion.arg_id, opinion);
      let deepest: Cluster | undefined;
      for (const id of new Set(opinion.cluster_ids)) {
        const cluster = byId.get(id);
        if (!cluster || cluster.level === 0) continue;
        counts.set(id, (counts.get(id) ?? 0) + 1);
        if (!deepest || cluster.level > deepest.level) deepest = cluster;
      }
      const id = deepest?.id ?? "";
      const members = byCluster.get(id) ?? [];
      members.push(opinion);
      byCluster.set(id, members);
    }
    return { byId, children, byCluster, counts, byOpinionId };
  }, [clusters, opinions, filteredIds]);

  const current = tree.byId.get(location.id);
  const visibleChildren = (tree.children.get(location.id) ?? []).filter(
    (child) => !filteredIds || tree.counts.has(child.id),
  );
  const cells: Cell[] = [
    ...visibleChildren.map(
      (cluster): Cell => ({
        kind: "cluster",
        cluster,
        count: filteredIds ? tree.counts.get(cluster.id) : cluster.value,
      }),
    ),
    ...(tree.byCluster.get(location.id) ?? []).map((opinion): Cell => ({ kind: "opinion", opinion })),
  ];
  const lastPage = Math.max(0, Math.ceil(cells.length / PAGE_SIZE) - 1);
  const page = Math.min(location.page, lastPage);
  const visibleCells = cells.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const selected = opinionId && tree.byOpinionId.get(opinionId);

  function navigate(nextTrail: typeof trail) {
    setOpinionId(undefined);
    setTrail(nextTrail);
  }

  function goToPage(nextPage: number) {
    navigate([...trail.slice(0, -1), { id: location.id, page: nextPage }]);
  }

  return (
    <Box h="100%" overflowY="auto" p={{ base: 2, md: 4 }}>
      <HStack justify="space-between" flexWrap="wrap" mb={2}>
        <Button size="sm" variant="outline" disabled={!current} onClick={() => navigate(trail.slice(0, -1))}>
          {labels.parent}
        </Button>
        {lastPage > 0 && (
          <HStack>
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => goToPage(page - 1)}>
              {labels.previous}
            </Button>
            <Text aria-live="polite" fontSize="sm">
              {page + 1} / {lastPage + 1}
            </Text>
            <Button size="sm" variant="outline" disabled={page === lastPage} onClick={() => goToPage(page + 1)}>
              {labels.next}
            </Button>
          </HStack>
        )}
      </HStack>
      {selected && <OpinionDetail result={result} opinion={selected} onClose={() => setOpinionId(undefined)} />}
      <Grid mt={2} templateColumns="repeat(3, minmax(0, 1fr))" gap={2}>
        {GRID_SLOTS.map((slot, index) => {
          if (slot === "center") {
            return (
              <Box
                key="center"
                display="grid"
                placeItems="center"
                p={2}
                bg="cyan.800"
                color="white"
                borderRadius="md"
                minH="92px"
              >
                <Text as="h3" fontWeight="semibold" fontSize="sm" overflowWrap="anywhere" textAlign="center">
                  {current?.label ?? (result.config.question || messages.report)}
                </Text>
              </Box>
            );
          }
          const cell = visibleCells[index < 4 ? index : index - 1];
          if (!cell) return <Box key={slot} aria-hidden borderWidth="1px" borderRadius="md" minH="92px" />;
          const label = cell.kind === "cluster" ? cell.cluster.label : cell.opinion.argument;
          return (
            <Button
              key={cell.kind === "cluster" ? `cluster:${cell.cluster.id}` : `opinion:${cell.opinion.arg_id}`}
              h="auto"
              minH="92px"
              minW={0}
              display="flex"
              flexDirection="column"
              gap={1}
              p={2}
              bg={cell.kind === "cluster" ? "cyan.50" : "gray.50"}
              variant="outline"
              whiteSpace="normal"
              onClick={() =>
                cell.kind === "cluster"
                  ? navigate([...trail, { id: cell.cluster.id, page: 0 }])
                  : setOpinionId(cell.opinion.arg_id)
              }
            >
              <Text lineClamp={4} overflowWrap="anywhere">
                {label}
              </Text>
              {cell.kind === "cluster" && cell.count !== undefined && (
                <Text color="gray.700" fontSize="xs">
                  {messages.opinionCount(cell.count)}
                </Text>
              )}
            </Button>
          );
        })}
      </Grid>
      {cells.length === 0 && <Text mt={2}>{messages.noItems}</Text>}
    </Box>
  );
}
