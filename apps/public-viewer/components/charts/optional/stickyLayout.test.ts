import type { Argument } from "@/type";
import { NOTE_HEIGHT, NOTE_WIDTH, buildStickyLayout } from "./stickyLayout";

it("can reveal every opinion without overlapping cards, even when the coordinates coincide", () => {
  const opinions: Argument[] = Array.from({ length: 40 }, (_, index) => ({
    arg_id: String(index),
    argument: "意見",
    comment_id: index,
    x: 0,
    y: 0,
    p: 0,
    cluster_ids: [],
  }));
  const { notes, maxLevel } = buildStickyLayout(opinions, 300, 350);
  expect(notes.map(({ id }) => id)).toEqual(opinions.map(({ arg_id }) => arg_id));
  expect(notes.some((note) => note.firstLevel === 0)).toBe(true);

  for (let level = 0; level <= maxLevel; level++) {
    const visible = notes.filter((note) => note.firstLevel <= level);
    const zoom = 2 ** level;
    for (const [index, note] of visible.entries()) {
      expect(
        visible
          .slice(index + 1)
          .some(
            (other) =>
              Math.abs(note.x - other.x) * zoom < NOTE_WIDTH && Math.abs(note.y - other.y) * zoom < NOTE_HEIGHT,
          ),
      ).toBe(false);
    }
    if (level === maxLevel) expect(visible).toHaveLength(opinions.length);
  }
});

it("keeps the original orientation and shows a few cards when looking at spread out coordinates", () => {
  const opinions: Argument[] = [
    { arg_id: "a", x: -8, y: -7 },
    { arg_id: "b", x: 0, y: 4 },
    { arg_id: "c", x: 8, y: 7 },
  ].map((point) => ({ ...point, argument: "意見", comment_id: 0, p: 0, cluster_ids: [] }));
  const { notes } = buildStickyLayout(opinions, 1000, 400);
  expect(notes.every(({ x, y }) => x > 0 && x < 1000 && y > 0 && y < 400)).toBe(true);
  expect(notes.some((note) => note.firstLevel === 0)).toBe(true);
  expect(notes[0].x).toBeLessThan(notes[2].x);
  expect(notes[0].y).toBeGreaterThan(notes[2].y);
});
