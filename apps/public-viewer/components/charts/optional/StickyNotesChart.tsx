import { useMessages } from "@/lib/i18n/LanguageContext";
import type { Result } from "@/type";
import { Box, Button, HStack, Text } from "@chakra-ui/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { OpinionDetail } from "./OpinionDetail";
import { NOTE_HEIGHT, NOTE_WIDTH, buildStickyLayout } from "./stickyLayout";

export function StickyNotesChart({ result, filteredIds }: { result: Result; filteredIds?: string[] }) {
  const messages = useMessages();
  const labels = messages.optionalViews;
  const viewport = useRef<HTMLDivElement>(null);
  const dots = useRef<HTMLCanvasElement>(null);
  const pendingScroll = useRef<{ left: number; top: number }>(null);
  const [size, setSize] = useState({ width: 300, height: 300 });
  const [scroll, setScroll] = useState({ left: 0, top: 0 });
  const [level, setLevel] = useState(0);
  const [opinionId, setOpinionId] = useState<string>();
  const zoom = 2 ** level;
  const { width, height } = size;
  const opinions = useMemo(
    () => new Map(result.arguments.map((opinion) => [opinion.arg_id, opinion])),
    [result.arguments],
  );
  const allowed = useMemo(() => filteredIds && new Set(filteredIds), [filteredIds]);
  const { notes, maxLevel } = useMemo(
    () => buildStickyLayout(result.arguments, width, height),
    [result.arguments, width, height],
  );

  useEffect(() => {
    const element = viewport.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      const width = Math.max(160, Math.floor(entry.contentRect.width));
      const height = Math.max(100, Math.floor(entry.contentRect.height));
      setSize((previous) => (previous.width === width && previous.height === height ? previous : { width, height }));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: Apply scrolling after the zoomed canvas has changed size.
  useLayoutEffect(() => {
    const element = viewport.current;
    if (!element || !pendingScroll.current) return;
    const { left, top } = pendingScroll.current;
    pendingScroll.current = null;
    element.scrollLeft = left;
    element.scrollTop = top;
    setScroll({ left: element.scrollLeft, top: element.scrollTop });
  }, [level]);

  function changeLevel(nextLevel: number) {
    const element = viewport.current;
    if (!element || nextLevel === level) return;
    const ratio = 2 ** (nextLevel - level);
    pendingScroll.current = {
      left: (element.scrollLeft + element.clientWidth / 2) * ratio - element.clientWidth / 2,
      top: (element.scrollTop + element.clientHeight / 2) * ratio - element.clientHeight / 2,
    };
    setLevel(nextLevel);
  }

  const eligibleNotes = useMemo(
    () => (allowed ? notes.filter((note) => allowed.has(note.id)) : notes),
    [allowed, notes],
  );
  useLayoutEffect(() => {
    const context = dots.current?.getContext("2d");
    if (!context) return;
    context.clearRect(0, 0, width, height);
    context.fillStyle = "#8b795a";
    for (const note of eligibleNotes) {
      if (note.firstLevel <= level) continue;
      const x = note.x * zoom - scroll.left;
      const y = note.y * zoom - scroll.top;
      if (x >= 0 && x < width && y >= 0 && y < height) context.fillRect(x, y, 2, 2);
    }
  }, [eligibleNotes, height, width, level, zoom, scroll]);

  const visibleNotes = eligibleNotes.filter(
    (note) =>
      note.firstLevel <= level &&
      note.x * zoom >= scroll.left - NOTE_WIDTH &&
      note.x * zoom <= scroll.left + width + NOTE_WIDTH &&
      note.y * zoom >= scroll.top - NOTE_HEIGHT &&
      note.y * zoom <= scroll.top + height + NOTE_HEIGHT,
  );
  const selected = opinionId && (!allowed || allowed.has(opinionId)) ? opinions.get(opinionId) : undefined;

  return (
    <Box h="100%" position="relative" display="flex" flexDirection="column" gap={2} p={2}>
      <HStack flexWrap="wrap" justify="space-between">
        <HStack>
          <Button
            size="sm"
            variant="outline"
            aria-label={labels.zoomOut}
            disabled={level === 0}
            onClick={() => changeLevel(level - 1)}
          >
            −
          </Button>
          <Text fontSize="sm" aria-live="polite">
            {zoom}×
          </Text>
          <Button
            size="sm"
            variant="outline"
            aria-label={labels.zoomIn}
            disabled={level >= maxLevel}
            onClick={() => changeLevel(level + 1)}
          >
            +
          </Button>
          <Button size="sm" variant="outline" disabled={level === 0} onClick={() => changeLevel(0)}>
            {labels.resetZoom}
          </Button>
        </HStack>
        <Text fontSize="sm" color="gray.700">
          {eligibleNotes.length ? labels.stickyHint : messages.noItems}
        </Text>
      </HStack>
      <Box
        ref={viewport}
        as="section"
        aria-label={messages.chartModes.stickyNotes}
        tabIndex={0}
        minH={0}
        flex="1"
        borderRadius="md"
        borderWidth="1px"
        overflow="auto"
        bg="gray.50"
        onScroll={(event) => setScroll({ left: event.currentTarget.scrollLeft, top: event.currentTarget.scrollTop })}
      >
        <Box
          w={width * zoom}
          h={height * zoom}
          position="relative"
          style={{
            backgroundImage: "radial-gradient(#cbd5e1 1px, transparent 1px)",
            backgroundSize: "16px 16px",
          }}
        >
          <canvas
            ref={dots}
            aria-hidden
            width={width}
            height={height}
            style={{ position: "absolute", left: scroll.left, top: scroll.top, pointerEvents: "none" }}
          />
          {visibleNotes.map(({ id, x, y }) => {
            const opinion = opinions.get(id);
            if (!opinion) return null;
            return (
              <Button
                key={id}
                position="absolute"
                left={x * zoom - NOTE_WIDTH / 2}
                top={y * zoom - NOTE_HEIGHT / 2}
                w={NOTE_WIDTH}
                h={NOTE_HEIGHT}
                p={2}
                variant="outline"
                bg="yellow.100"
                borderColor="yellow.500"
                whiteSpace="normal"
                aria-pressed={opinionId === id}
                title={opinion.argument}
                onClick={() => setOpinionId(id)}
              >
                <Text lineClamp={3} overflowWrap="anywhere">
                  {opinion.argument}
                </Text>
              </Button>
            );
          })}
        </Box>
      </Box>
      {selected && (
        <Box position="absolute" insetInline={4} bottom={4} maxH="50%" overflowY="auto" shadow="md" zIndex={1}>
          <OpinionDetail result={result} opinion={selected} onClose={() => setOpinionId(undefined)} />
        </Box>
      )}
    </Box>
  );
}
