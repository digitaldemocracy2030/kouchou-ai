import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Argument, Cluster, Config } from "@/type";
import { render } from "@testing-library/react";
import type { PlotMouseEvent } from "plotly.js";
import { ScatterChart } from "../ScatterChart";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

// Plotly を実描画せず、ScatterChart が ChartCore に渡したクリックハンドラを捕まえる
const captured: { onClick?: (event: PlotMouseEvent) => void } = {};
jest.mock("../ChartCore", () => ({
  ChartCore: ({ onClick }: { onClick?: (event: PlotMouseEvent) => void }) => {
    captured.onClick = onClick;
    return null;
  },
}));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const clusters: Cluster[] = [
  { id: "c1", level: 1, label: "cluster-c1", takeaway: "", value: 1, parent: "", density_rank_percentile: 0.1 },
];

// 結果 JSON の arguments[].url を持つ点を描き、その点のクリックを模す
function clickPoint(url: string, viaArgumentList = false) {
  const args: Argument[] = [
    { arg_id: "a1", argument: "意見", comment_id: 1, x: 0, y: 0, p: 0, cluster_ids: ["c1"], url },
  ];
  render(
    <Provider>
      <ScatterChart
        clusterList={clusters}
        argumentList={args}
        targetLevel={1}
        config={{ enable_source_link: true } as Config}
      />
    </Provider>,
  );
  const customdata = viaArgumentList ? { arg_id: "a1", cluster_id: "c1" } : { arg_id: "a1", url, cluster_id: "c1" };
  captured.onClick?.({ points: [{ customdata }] } as unknown as PlotMouseEvent);
}

describe("ScatterChart の点クリックで開くソース URL", () => {
  let open: jest.SpyInstance;
  beforeEach(() => {
    open = jest.spyOn(window, "open").mockImplementation(() => null);
  });
  afterEach(() => {
    open.mockRestore();
  });

  it.each([
    "javascript:alert(document.cookie)",
    " JavaScript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    // ホスト名を持てるが http(s) でないスキーム
    "javascript://example.com/%0Aalert(1)",
    "ftp://example.com/file",
    // 「//」の直後のホスト名が空。ブラウザの URL 解析はホスト名を補うが、report.html と公開 API の絞り込みは通さない
    "https:///example.com/x",
    "https:example.com/x",
    "https:/example.com/x",
    "https:\\\\example.com/x",
    "http:///example.com",
  ])("http(s) の絶対 URL でないもの (%s) は開かない", (url) => {
    clickPoint(url);
    expect(open).not.toHaveBeenCalled();
  });

  it("customdata に url が無く argumentList から引く経路でも、http(s) でない URL は開かない", () => {
    clickPoint("javascript:alert(1)", true);
    expect(open).not.toHaveBeenCalled();
  });

  it.each([
    "https://example.com/comments/1",
    "http://example.com/a?b=c#d",
    "HTTPS://Example.com/X",
    "https://例え.jp/パス?q=日本語",
    "https://example.com:8443/x",
    "https://user@example.com/x",
    "http://[::1]:8080/x",
  ])("http(s) の URL (%s) はこれまでどおり開く", (url) => {
    clickPoint(url);
    expect(open).toHaveBeenCalledWith(url, "_blank", "noopener,noreferrer");
  });
});
