import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import type { Argument, Cluster } from "@/type";
import { render, screen } from "@testing-library/react";
import { ScatterChart } from "../ScatterChart";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

jest.mock("../ChartCore", () => ({ ChartCore: () => null }));
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const clusters: Cluster[] = [
  { id: "c1", level: 1, label: "グループ", takeaway: "", value: 1, parent: "", density_rank_percentile: 0.1 },
];
const args: Argument[] = [{ arg_id: "a1", argument: "意見", comment_id: 0, x: 0, y: 0, p: 0, cluster_ids: ["c1"] }];

function renderChart(props: Partial<React.ComponentProps<typeof ScatterChart>> = {}) {
  return render(
    <Provider>
      <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} {...props} />
    </Provider>,
  );
}

const CAPTION = "点 1 つが意見 1 件です。近い点ほど内容が似ています。縦軸・横軸に意味はありません。";

describe("散布図の下の一行の説明（#1212）", () => {
  it("「?」を開かなくても、点と距離と軸の見方が読める", () => {
    renderChart();
    expect(screen.getByText(CAPTION)).toBeVisible();
  });

  it("操作する人以外も見る全画面でも出す", () => {
    renderChart({ isFullscreen: true });
    expect(screen.getByText(CAPTION)).toBeVisible();
  });

  it("濃い意見の表示で、絞り込みの結果が 0 件でも出す", () => {
    renderChart({ isDensityView: true, filteredArgumentIds: [] });
    expect(screen.getByText(CAPTION)).toBeVisible();
  });

  it("英語表示では英語で出す", () => {
    window.history.replaceState(null, "", "/?lang=en");
    try {
      render(
        <Provider>
          <LanguageProvider>
            <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} />
          </LanguageProvider>
        </Provider>,
      );
      expect(screen.getByText(/Each point is one opinion/)).toBeVisible();
    } finally {
      window.history.replaceState(null, "", "/");
      window.localStorage.clear();
    }
  });
});
