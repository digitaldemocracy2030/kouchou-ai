import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Argument, Cluster, Comments, Config } from "@/type";
import { render } from "@testing-library/react";
import { ScatterChart } from "../ScatterChart";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

// Plotly を実描画せず、ScatterChart が渡した trace の hover text だけを捕まえる
const captured: { data: unknown[] } = { data: [] };
jest.mock("../ChartCore", () => ({
  ChartCore: ({ data }: { data: unknown[] }) => {
    captured.data = data;
    return null;
  },
}));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const clusters: Cluster[] = [
  { id: "c1", level: 1, label: "交通", takeaway: "", value: 2, parent: "", density_rank_percentile: 0.1 },
];
const args: Argument[] = [
  { arg_id: "a1", argument: "バスの本数を増やしてほしい", comment_id: 7, x: 0, y: 0, p: 0, cluster_ids: ["c1"] },
  { arg_id: "a2", argument: "駅前に駐輪場がほしい", comment_id: 8, x: 1, y: 1, p: 0, cluster_ids: ["c1"] },
];
const comments: Comments = { "7": { comment: "バスが少なくて困っています" } };

function hoverTexts(): string[] {
  return captured.data.flatMap((trace) => {
    const text = (trace as { text?: unknown }).text;
    return Array.isArray(text) ? (text as string[]) : [];
  });
}

function element(props: { textSearch?: string; filteredArgumentIds?: string[]; config?: Config; comments?: Comments }) {
  return (
    <Provider>
      <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} {...props} />
    </Provider>
  );
}

describe("散布図の吹き出しで、検索語と一致した箇所を太字にする（#1421）", () => {
  it("検索していないときは、意見の文に太字を足さない", () => {
    render(element({}));
    expect(hoverTexts().join("\n")).toContain("<br>バスの本数を増やしてほしい");
    expect(hoverTexts().join("\n")).not.toContain("<b>バス</b>");
  });

  it("検索中は、一致した意見の文の、一致した箇所だけを太字にする", () => {
    render(element({ textSearch: "バス", filteredArgumentIds: ["a1"] }));
    const matched = hoverTexts().filter((text) => text.includes("バス"));
    // グループ名の太字はこれまでどおりで、意見の文は一致した箇所だけが太字になる
    expect(matched).toEqual(["<b>交通</b><br><b>バス</b>の本数を増やしてほしい"]);
  });

  it("検索語を変えると、太字の箇所も変わる。解除すると元に戻る", () => {
    const view = render(element({ textSearch: "バス", filteredArgumentIds: ["a1"] }));
    expect(hoverTexts().join("\n")).toContain("<b>バス</b>の本数");
    view.rerender(element({ textSearch: "本数", filteredArgumentIds: ["a1"] }));
    expect(hoverTexts().join("\n")).toContain("バスの<b>本数</b>を増やしてほしい");
    expect(hoverTexts().join("\n")).not.toContain("<b>バス</b>");
    view.rerender(element({}));
    expect(hoverTexts().join("\n")).toContain("<br>バスの本数を増やしてほしい");
    expect(hoverTexts().join("\n")).not.toContain("<b>本数</b>");
  });

  it("元コメントの本文は、検索の対象ではないので太字にしない", () => {
    render(
      element({
        textSearch: "バス",
        filteredArgumentIds: ["a1"],
        config: { enable_original_comments: true } as Config,
        comments,
      }),
    );
    const text = hoverTexts().join("\n");
    expect(text).toContain("<b>バス</b>の本数");
    expect(text).toContain("バスが少なくて困っています");
    expect(text).not.toContain("<b>バス</b>が少なくて");
  });
});
