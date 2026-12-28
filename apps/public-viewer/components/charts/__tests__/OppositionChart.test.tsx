import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Argument, OppositionAxis, Result } from "@/type";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { oppositionPlugin } from "../plugins/opposition";
import type { ChartRenderContext } from "../plugins/types";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const opinion = (id: string, clusterId = "g1", url?: string): Argument => ({
  arg_id: id,
  argument: `意見-${id}`,
  comment_id: 0,
  x: 0,
  y: 0,
  p: 0,
  cluster_ids: ["0", clusterId],
  url,
});
const axis = (extra: Partial<OppositionAxis> = {}): OppositionAxis => ({
  id: "axis-1",
  cluster_id: "g1",
  name: "車か徒歩か",
  left_pole: "車を優先",
  right_pole: "徒歩を優先",
  scores: {},
  ...extra,
});
function report(args: Argument[], axes: OppositionAxis[], config = {}): Result {
  const group = (id: string, level: number, label: string) => ({
    id,
    level,
    label,
    parent: "",
    takeaway: "",
    value: 1,
  });
  return {
    clusters: [group("0", 0, "全体"), group("g1", 1, "交通"), group("g2", 1, "医療")],
    arguments: args,
    config,
    opposition_axes: axes,
  } as unknown as Result;
}

function show(result: Result, context: Partial<ChartRenderContext> = {}) {
  return render(
    <Provider>
      {oppositionPlugin.render({ result, selectedChart: "opposition", isFullscreen: false, ...context })}
    </Provider>,
  );
}

/** 極の見出しの側に並ぶ「スコアと意見」 */
function side(title: string) {
  const box = screen.getByRole("heading", { name: title }).parentElement;
  if (!box) throw new Error("極の枠が無い");
  return { box, rows: Array.from(box.querySelectorAll("li"), (row) => row.textContent) };
}

const scored = Object.fromEntries([3, 1, 4, 6, 2, 5].map((score) => [`s${score}`, score]));
const scoredArgs = Object.keys(scored).map((id) => opinion(id));

describe("対立軸ビュー", () => {
  it("1〜3 を左の極、4〜6 を右の極に分け、それぞれ極に近い順に並べる", () => {
    show(report(scoredArgs, [axis({ scores: scored })]));
    expect(side("車を優先").rows).toEqual(["1意見-s1", "2意見-s2", "3意見-s3"]);
    expect(side("徒歩を優先").rows).toEqual(["6意見-s6", "5意見-s5", "4意見-s4"]);
  });

  it("該当なし・未採点・範囲外のスコアは、どちらの極にも入れず件数で示す", () => {
    const args = ["left", "none", "missing", "zero", "seven", "half", "toString"].map((id) => opinion(id));
    show(
      report(
        [...args, opinion("other", "g2")],
        [axis({ scores: { left: 1, none: null, zero: 0, seven: 7, half: 3.5, other: 1 } })],
      ),
    );
    expect(side("車を優先").rows).toEqual(["1意見-left"]);
    expect(side("徒歩を優先").rows).toEqual([]);
    expect(screen.getByText(/意見 7件/)).toHaveTextContent("意見 7件 · 該当なし 1件 · 未採点 5件");
  });

  it("フィルタ中は、一致した意見だけを並べ、件数もフィルター後と示す", () => {
    const result = report(scoredArgs, [axis({ scores: scored })]);
    show(result, { filteredArgumentIds: ["s2", "s6"] });
    expect(side("車を優先").rows).toEqual(["2意見-s2"]);
    expect(side("徒歩を優先").rows).toEqual(["6意見-s6"]);
    expect(screen.getByText(/意見 2件（フィルター後）/)).toBeInTheDocument();
    expect(screen.queryByText(/未採点/)).not.toBeInTheDocument();
  });

  it("20 件を超える意見は、残りの件数を示して 20 件ずつ追加で表示する", () => {
    const args = Array.from({ length: 45 }, (_, i) => opinion(`n${i}`));
    show(report(args, [axis({ scores: Object.fromEntries(args.map((item) => [item.arg_id, 1])) })]));
    expect(side("車を優先").rows).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "さらに表示 (残り25件)" }));
    expect(side("車を優先").rows).toHaveLength(40);
    fireEvent.click(screen.getByRole("button", { name: "さらに表示 (残り5件)" }));
    expect(new Set(side("車を優先").rows).size).toBe(45);
    expect(screen.queryByRole("button", { name: /さらに表示/ })).not.toBeInTheDocument();
  });

  it("出典リンクは、設定が有効で出典のある意見にだけ付ける", () => {
    const args = [opinion("a", "g1", "https://example.test/a"), opinion("b")];
    const axes = [axis({ scores: { a: 1, b: 6 } })];
    const { unmount } = show(report(args, axes, { enable_source_link: true }));
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["https://example.test/a"]);
    expect(within(side("車を優先").box).getByRole("link")).toHaveAttribute("rel", "noopener noreferrer");
    unmount();
    show(report(args, axes, { enable_source_link: false }));
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("合意点・対立点は、空や文字列でない項目を除いて並べ、無ければ見出しも出さない", () => {
    show(
      report(
        [opinion("a")],
        [axis({ scores: { a: 1 }, agreements: ["安全は大事", "", null, 3] as never, conflicts: [] })],
      ),
    );
    const agreements = screen.getByText("合意できそうな点").closest("details");
    expect(Array.from(agreements?.querySelectorAll("li") ?? [], (item) => item.textContent)).toEqual(["安全は大事"]);
    expect(screen.queryByText("根本的に対立する点")).not.toBeInTheDocument();
  });

  it("話題を選ぶと話題だけを、軸を選ぶと今の話題と軸を伝える", () => {
    const onOppositionSelectionChange = jest.fn();
    const axes = [axis(), axis({ id: "axis-2", name: "速さか静かさか" }), axis({ id: "axis-3", cluster_id: "g2" })];
    show(report([opinion("a")], axes), {
      oppositionSelection: { clusterId: "g1", axisId: "axis-2" },
      onOppositionSelectionChange,
    });
    expect(screen.getByRole("heading", { name: "速さか静かさか" })).toBeInTheDocument();
    const axisSelect = screen.getByLabelText("対立軸");
    // 別の話題の軸は選択肢に混ぜない
    expect(within(axisSelect).getAllByRole("option")).toHaveLength(2);
    fireEvent.change(axisSelect, { target: { value: "axis-1" } });
    fireEvent.change(screen.getByLabelText("話題"), { target: { value: "g2" } });
    expect(onOppositionSelectionChange.mock.calls).toEqual([
      [{ clusterId: "g1", axisId: "axis-1" }],
      [{ clusterId: "g2" }],
    ]);
  });

  it("使える対立軸が無いレポートでは、この表示を選べないようにする", () => {
    const [mode] = oppositionPlugin.manifest.modes;
    expect(mode.canBeDisabled).toBe(true);
    expect(mode.isDisabled?.(report([], []))).toBe(true);
    // 存在しない話題の軸だけでも使えない
    expect(mode.isDisabled?.(report([], [axis({ cluster_id: "missing" })]))).toBe(true);
    expect(mode.isDisabled?.(report([], [axis()]))).toBe(false);
  });

  it("濃さの絞り込みで軸が落ちても、絞り込み前のレポートの軸で表示する", () => {
    const full = report(scoredArgs, [axis({ scores: scored })]);
    show({ ...full, opposition_axes: undefined }, { modeResult: full });
    expect(side("車を優先").rows).toHaveLength(3);
  });
});
