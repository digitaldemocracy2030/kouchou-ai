import { StickyNote } from "lucide-react";
import dynamic from "next/dynamic";
import type { ChartPlugin } from "./types";

const StickyNotesChart = dynamic(() =>
  import("../optional/StickyNotesChart").then((module) => module.StickyNotesChart),
);

export const stickyNotesPlugin: ChartPlugin = {
  manifest: {
    id: "sticky-notes",
    name: "付箋",
    description: "意見の地図を拡大すると個々の意見を付箋で読めます",
    version: "1.0.0",
    icon: StickyNote,
    modes: [
      {
        id: "stickyNotes",
        label: "付箋",
        icon: StickyNote,
        isOptional: true,
        showsOpinions: true,
        canBeDisabled: true,
        isDisabled: ({ arguments: opinions }) => !opinions.some(({ x, y }) => Number.isFinite(x) && Number.isFinite(y)),
        disabledTooltip: "位置情報のある意見がありません",
      },
    ],
  },
  canHandle: (mode) => mode === "stickyNotes",
  render: ({ result, filteredArgumentIds }) => <StickyNotesChart result={result} filteredIds={filteredArgumentIds} />,
};
