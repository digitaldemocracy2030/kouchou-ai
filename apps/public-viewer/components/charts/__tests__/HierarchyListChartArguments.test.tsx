import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Argument, Cluster } from "@/type";
import { fireEvent, render, screen } from "@testing-library/react";
import { HierarchyListChart } from "../HierarchyListChart";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const cluster = (id: string, value: number): Cluster => ({
  id,
  level: 1,
  parent: "",
  value,
  label: `グループ${id}`,
  takeaway: "",
  density_rank_percentile: 0.5,
});
const opinions = (prefix: string, clusterId: string, count: number): Argument[] =>
  Array.from({ length: count }, (_, i) => ({
    arg_id: `${prefix}${i}`,
    argument: `意見${prefix}${i}`,
    comment_id: 0,
    x: 0,
    y: 0,
    p: 0,
    cluster_ids: [clusterId],
  }));

function show(argumentList: Argument[], filteredArgumentIds?: string[]) {
  render(
    <Provider>
      <HierarchyListChart
        clusterList={[cluster("A", 13), cluster("B", 2)]}
        argumentList={argumentList}
        filteredArgumentIds={filteredArgumentIds}
      />
    </Provider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "すべて開く" }));
}

/** 一致しないものとして薄く表示されているか */
function isFaded(element: HTMLElement) {
  for (let node: HTMLElement | null = element; node; node = node.parentElement) {
    if (Number(getComputedStyle(node).opacity || 1) < 1) return true;
  }
  return false;
}

describe("HierarchyListChart の個別データ", () => {
  it("10 件を超える意見は残りの件数を示し、押すと全件を出し、もう一度押すと戻る", () => {
    show([...opinions("a", "A", 13), ...opinions("b", "B", 2)]);
    const shown = () => screen.getAllByText(/^意見a/).length;
    expect(shown()).toBe(10);
    fireEvent.click(screen.getByRole("button", { name: "さらに表示 (残り3件)" }));
    expect(shown()).toBe(13);
    fireEvent.click(screen.getByRole("button", { name: "表示を減らす" }));
    expect(shown()).toBe(10);
  });

  it("フィルタ中は、一致しない意見と、一致が 1 件も無いグループだけを薄くする", () => {
    show([...opinions("a", "A", 3), ...opinions("b", "B", 2)], ["a1"]);
    expect(isFaded(screen.getByText("意見a1"))).toBe(false);
    expect(isFaded(screen.getByText("意見a0"))).toBe(true);
    // 一部だけ一致するグループは薄くしない
    expect(isFaded(screen.getByText(/^グループA/))).toBe(false);
    expect(isFaded(screen.getByText(/^グループB/))).toBe(true);
  });
});
