import { Grid3X3 } from "lucide-react";
import dynamic from "next/dynamic";
import type { ChartPlugin } from "./types";

const MandalartChart = dynamic(() => import("../optional/MandalartChart").then((module) => module.MandalartChart));

export const mandalartPlugin: ChartPlugin = {
  manifest: {
    id: "mandalart",
    name: "マンダラート",
    description: "グループや意見を中心と周囲8マスでたどります",
    version: "1.0.0",
    icon: Grid3X3,
    modes: [
      {
        id: "mandalart",
        label: "マンダラート",
        icon: Grid3X3,
        isOptional: true,
        showsOpinions: true,
      },
    ],
  },
  canHandle: (mode) => mode === "mandalart",
  render: ({ result, filteredArgumentIds }) => <MandalartChart result={result} filteredIds={filteredArgumentIds} />,
};
