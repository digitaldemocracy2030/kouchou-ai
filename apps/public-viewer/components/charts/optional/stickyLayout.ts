import type { Argument } from "@/type";

export const NOTE_WIDTH = 132;
export const NOTE_HEIGHT = 68;
const CELL_WIDTH = NOTE_WIDTH + 8;
const CELL_HEIGHT = NOTE_HEIGHT + 8;

type PositionedNote = {
  id: string;
  x: number;
  y: number;
  firstLevel: number;
};

export function buildStickyLayout(opinions: Argument[], width: number, height: number) {
  const points = opinions.filter(({ x, y }) => Number.isFinite(x) && Number.isFinite(y));
  if (points.length === 0) return { notes: [], maxLevel: 0 };
  let minX = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  for (const { x, y } of points) {
    minX = Math.min(minX, x);
    maxX = Math.max(maxX, x);
    minY = Math.min(minY, y);
    maxY = Math.max(maxY, y);
  }
  const halfX = maxX / 2 - minX / 2;
  const halfY = maxY / 2 - minY / 2;
  const halfSpan = Math.max(halfX, halfY);
  const scale = Math.max(0, Math.min(width - CELL_WIDTH, height - CELL_HEIGHT)) / 2;
  let maxLevel = 3;
  const capacity = (zoom: number) =>
    Math.floor((width * zoom) / CELL_WIDTH) * Math.floor((height * zoom) / CELL_HEIGHT);
  while (capacity(2 ** maxLevel) < points.length * 2) maxLevel++;
  const zoom = 2 ** maxLevel;
  const columns = Math.floor((width * zoom) / CELL_WIDTH);
  const rows = Math.floor((height * zoom) / CELL_HEIGHT);
  const used = new Map<number, number>();
  const notes: PositionedNote[] = [];

  // Skip runs of occupied cells, including unusually dense inputs with identical coordinates.
  function firstFree(start: number) {
    let cell = start;
    let next = used.get(cell);
    while (next !== undefined) {
      const parent = used.get(next);
      if (parent !== undefined) used.set(cell, parent);
      cell = next;
      next = parent;
    }
    return cell;
  }

  for (const point of points) {
    const offsetX = halfSpan ? ((point.x / 2 - minX / 2 - halfX / 2) / halfSpan) * scale : 0;
    const offsetY = halfSpan ? ((point.y / 2 - minY / 2 - halfY / 2) / halfSpan) * scale : 0;
    const gridX = Math.min(columns - 1, Math.floor(((width / 2 + offsetX) * zoom) / CELL_WIDTH));
    const gridY = Math.min(rows - 1, Math.floor(((height / 2 - offsetY) * zoom) / CELL_HEIGHT));
    const rowOffset = gridY % 2 === 0 ? gridX : columns - 1 - gridX;
    const wanted = gridY * columns + rowOffset;
    const cell = firstFree(wanted);
    used.set(cell, firstFree((cell + 1) % (columns * rows)));
    const y = Math.floor(cell / columns);
    const column = cell % columns;
    const x = y % 2 === 0 ? column : columns - 1 - column;
    notes.push({
      id: point.arg_id,
      x: ((x + 0.5) * CELL_WIDTH) / zoom,
      y: ((y + 0.5) * CELL_HEIGHT) / zoom,
      firstLevel: maxLevel,
    });
  }

  // Once a note is visible, keep it visible on subsequent zoom levels.
  for (let level = 0; level < maxLevel; level++) {
    const stageZoom = 2 ** level;
    const stage = new Map<string, PositionedNote[]>();
    const add = (note: PositionedNote) => {
      const x = Math.floor((note.x * stageZoom) / CELL_WIDTH);
      const y = Math.floor((note.y * stageZoom) / CELL_HEIGHT);
      const key = `${x}:${y}`;
      const bucket = stage.get(key) ?? [];
      bucket.push(note);
      stage.set(key, bucket);
    };
    for (const note of notes) if (note.firstLevel < level) add(note);
    for (const note of notes) {
      if (note.firstLevel < level) continue;
      const centerX = note.x * stageZoom;
      const centerY = note.y * stageZoom;
      if (
        centerX < NOTE_WIDTH / 2 ||
        centerX > width * stageZoom - NOTE_WIDTH / 2 ||
        centerY < NOTE_HEIGHT / 2 ||
        centerY > height * stageZoom - NOTE_HEIGHT / 2
      )
        continue;
      const x = Math.floor(centerX / CELL_WIDTH);
      const y = Math.floor(centerY / CELL_HEIGHT);
      let overlaps = false;
      for (let dx = -1; dx <= 1 && !overlaps; dx++) {
        for (let dy = -1; dy <= 1 && !overlaps; dy++) {
          overlaps = (stage.get(`${x + dx}:${y + dy}`) ?? []).some(
            (other) =>
              Math.abs(note.x - other.x) * stageZoom < NOTE_WIDTH &&
              Math.abs(note.y - other.y) * stageZoom < NOTE_HEIGHT,
          );
        }
      }
      if (!overlaps) {
        note.firstLevel = level;
        add(note);
      }
    }
  }

  return { notes, maxLevel };
}
