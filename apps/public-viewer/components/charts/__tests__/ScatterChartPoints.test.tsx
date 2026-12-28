import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import type { Argument, Cluster, Config } from "@/type";
import { act, render } from "@testing-library/react";
import { ScatterChart } from "../ScatterChart";
import { CLUSTER_COLORS } from "../clusterColors";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

type Trace = {
  x: number[];
  y: number[];
  mode: string;
  text?: string[] | string;
  hoverinfo?: string;
  marker?: { color: string | string[] };
  customdata?: { arg_id: string; url?: string; cluster_id: string }[];
};
type Note = { x: number; y: number; text: string; bgcolor: string };
type ChartProps = {
  data: Trace[];
  layout: { annotations: Note[]; shapes: { name?: string; path: string }[]; uirevision?: unknown };
  config: Record<string, unknown>;
};

// Plotly を実描画せず、渡された点・ラベル・設定を取り出す
let latest: ChartProps;
jest.mock("../ChartCore", () => ({
  ChartCore: (props: ChartProps) => {
    latest = props;
    return null;
  },
}));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const cluster = (id: string, level: number, parent: string, extra: Partial<Cluster> = {}): Cluster => ({
  id,
  level,
  label: `名前-${id}`,
  takeaway: "",
  value: 1,
  parent,
  density_rank_percentile: 0.1,
  ...extra,
});
const arg = (id: string, x: number, y: number, clusterIds: string[], url?: string): Argument => ({
  arg_id: id,
  argument: `意見-${id}`,
  comment_id: 0,
  x,
  y,
  p: 0,
  cluster_ids: clusterIds,
  url,
});

const clusters = [cluster("1_0", 1, "0"), cluster("1_1", 1, "0"), cluster("2_0", 2, "1_0"), cluster("2_1", 2, "1_1")];
const args = [
  arg("a1", 1, 10, ["1_0", "2_0"], "https://example.test/a1"),
  arg("a2", 2, 30, ["1_0", "2_0"]),
  arg("b1", 6, -4, ["1_1", "2_1"], "https://example.test/b1"),
  arg("b2", 9, -8, ["1_1", "2_1"]),
  arg("b3", 9, -6, ["1_1", "2_1"]),
];

function show(props: Partial<React.ComponentProps<typeof ScatterChart>> = {}) {
  const element = (override: Partial<React.ComponentProps<typeof ScatterChart>>) => (
    <Provider>
      <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} {...props} {...override} />
    </Provider>
  );
  const { rerender } = render(element({}));
  return (override: Partial<React.ComponentProps<typeof ScatterChart>>) => rerender(element(override));
}

/** 描かれた全トレースの点を、意見の ID ごとの座標・色・ホバー・埋め込んだ情報に直す */
function drawnPoints() {
  return latest.data
    .filter((trace) => trace.mode === "markers")
    .flatMap((trace) =>
      trace.x.map((x, i) => ({
        id: trace.customdata?.[i]?.arg_id,
        x,
        y: trace.y[i],
        color: Array.isArray(trace.marker?.color) ? trace.marker.color[i] : trace.marker?.color,
        hover: trace.hoverinfo === "skip" ? undefined : trace.text?.[i],
        meta: trace.customdata?.[i],
      })),
    );
}
const idsOf = (points: ReturnType<typeof drawnPoints>) => [...new Set(points.map((point) => point.id))].sort();

describe("ScatterChart の点", () => {
  it.each([
    ["フィルタなし", undefined],
    ["フィルタ中", ["a1", "b2"]],
    ["一致が 0 件", []],
  ])("%s: 全意見を、その意見の座標・出典・所属のまま描く", (_, filteredArgumentIds) => {
    show({ filteredArgumentIds });
    const points = drawnPoints();
    expect(idsOf(points)).toEqual(["a1", "a2", "b1", "b2", "b3"]);
    for (const point of points) {
      const source = args.find((item) => item.arg_id === point.id);
      expect([point.x, point.y]).toEqual([source?.x, source?.y]);
      expect(point.meta).toEqual({ arg_id: source?.arg_id, url: source?.url, cluster_id: source?.cluster_ids[0] });
    }
  });

  it("フィルタなしでは、どの点もグループの色で描き、ホバーにグループ名とその意見を出す", () => {
    show();
    const points = drawnPoints();
    for (const point of points) {
      const inFirst = point.id?.startsWith("a");
      expect(point.color).toBe(CLUSTER_COLORS[inFirst ? 0 : 1]);
      expect(point.hover).toContain(inFirst ? "名前-1_0" : "名前-1_1");
      expect(point.hover).toContain(`意見-${point.id}`);
      expect(point.hover).not.toContain("所属:");
    }
  });

  it("フィルタなしでは、1 つの意見を 1 回だけ描き、ホバーに元コメントと出典の案内も出す", () => {
    show({
      config: { enable_source_link: true, enable_original_comments: true } as Config,
      comments: { "0": { comment: "公開した本文" } },
    });
    const points = drawnPoints();
    expect(points.map((point) => point.id).sort()).toEqual(["a1", "a2", "b1", "b2", "b3"]);
    for (const point of points) expect(point.hover).toContain("公開した本文");
    expect(points.find((point) => point.id === "a1")?.hover).toContain("クリックしてソースを見る");
  });

  it("フィルタ中は、一致した点だけをグループの色とホバーつきで描き、ほかは灰色でホバーを出さない", () => {
    show({ filteredArgumentIds: ["a1", "b2"] });
    const points = drawnPoints();
    const matched = points.filter((point) => point.color !== "#cccccc");
    expect(matched.map((point) => [point.id, point.color])).toEqual([
      ["a1", CLUSTER_COLORS[0]],
      ["b2", CLUSTER_COLORS[1]],
    ]);
    for (const point of matched) expect(point.hover).toContain(`意見-${point.id}`);
    const rest = points.filter((point) => point.color === "#cccccc");
    expect(idsOf(rest)).toEqual(["a2", "b1", "b3"]);
    for (const point of rest) expect(point.hover).toBeUndefined();
  });

  it("同じ意見のオブジェクトのままフィルタ・階層・意見の一覧が変わっても、描く点が追従する", () => {
    const update = show({ filteredArgumentIds: ["a1"] });
    update({ filteredArgumentIds: ["b1"] });
    expect(
      drawnPoints()
        .filter((point) => point.hover)
        .map((point) => point.id),
    ).toEqual(["b1"]);

    update({ filteredArgumentIds: undefined, targetLevel: 2 });
    expect(new Set(drawnPoints().map((point) => point.meta?.cluster_id))).toEqual(new Set(["2_0", "2_1"]));

    update({ filteredArgumentIds: undefined, targetLevel: 2, argumentList: args.slice(0, 2) });
    expect(idsOf(drawnPoints())).toEqual(["a1", "a2"]);
  });

  it("出典を見る案内は、設定が有効で出典のある意見のホバーにだけ添える", () => {
    const update = show({ filteredArgumentIds: ["a1", "a2"], config: { enable_source_link: true } as Config });
    const hoverOf = (id: string) => drawnPoints().find((point) => point.id === id && point.hover)?.hover;
    expect(hoverOf("a1")).toContain("クリックしてソースを見る");
    expect(hoverOf("a2")).not.toContain("クリックしてソースを見る");

    update({ config: { enable_source_link: false } as Config });
    expect(hoverOf("a1")).not.toContain("クリックしてソースを見る");
  });

  it("元コメントの公開をやめる・本文が変わると、ホバーにも反映する", () => {
    const config = { enable_original_comments: true } as Config;
    const update = show({ filteredArgumentIds: ["a1"], config, comments: { "0": { comment: "公開した本文" } } });
    const hover = () => drawnPoints().find((point) => point.hover)?.hover;
    expect(hover()).toContain("公開した本文");
    update({ config: { enable_original_comments: false } as Config });
    expect(hover()).not.toContain("公開した本文");
  });
});

describe("ScatterChart の濃い意見の帰属", () => {
  // 3 階層。最深の 3_0 は 1_0 の、3_1 は 1_1 の孫。3_x は親が見つからない
  const deep = [
    cluster("1_0", 1, "0"),
    cluster("1_1", 1, "0"),
    cluster("2_0", 2, "1_0"),
    cluster("2_1", 2, "1_1"),
    cluster("3_0", 3, "2_0"),
    cluster("3_1", 3, "2_1"),
    cluster("3_x", 3, "missing"),
  ];
  const deepArgs = [arg("a1", 1, 1, ["1_0", "2_0", "3_0"]), arg("b1", 2, 2, ["3_1"]), arg("x1", 3, 3, ["3_x"])];

  it.each([
    ["フィルタなし", undefined],
    ["フィルタ中", ["a1", "b1", "x1"]],
  ])("%s: ホバーに、中間の階層ではなく第一階層のグループ名を出す", (_, filteredArgumentIds) => {
    show({ clusterList: deep, argumentList: deepArgs, targetLevel: 3, isDensityView: true, filteredArgumentIds });
    const expected: Record<string, string> = { a1: "所属: 名前-1_0", b1: "所属: 名前-1_1", x1: "所属: 不明" };
    const points = drawnPoints();
    expect(points.length).toBeGreaterThanOrEqual(3);
    for (const point of points) expect(point.hover).toContain(expected[point.id ?? ""]);
  });

  it.each([
    ["親の指定が循環している", "2_1"],
    ["親の指定が無い", ""],
  ])("%sときは、止まらずに所属を不明にする", (_, parent) => {
    const loop = [cluster("2_0", 2, parent), cluster("2_1", 2, "2_0")];
    show({ clusterList: loop, argumentList: [arg("a1", 1, 1, ["2_0"])], targetLevel: 2, isDensityView: true });
    expect(drawnPoints()[0].hover).toContain("所属: 不明");
  });
});

describe("ScatterChart のラベルと設定", () => {
  it("ラベルを、フィルタに関係なくグループの全意見の中心に置く", () => {
    const update = show({ showClusterLabels: true });
    const placed = () => latest.layout.annotations.map(({ text, x, y }) => ({ text, x, y }));
    const expected = [
      { text: "名前-1_0", x: 1.5, y: 20 },
      { text: "名前-1_1", x: 8, y: -6 },
    ];
    expect(placed()).toEqual(expected);
    update({ filteredArgumentIds: ["a1", "b2"] });
    expect(placed()).toEqual(expected);
  });

  it("フィルタに一致する意見が無いグループだけ、ラベルの背景を薄くする", () => {
    const alphaOf = (note: Note) => Number.parseInt(note.bgcolor.slice(7), 16);
    const update = show({ showClusterLabels: true });
    const [first, second] = latest.layout.annotations;
    expect(first.bgcolor).toMatch(new RegExp(`^${CLUSTER_COLORS[0]}[0-9a-f]{2}$`));

    update({ filteredArgumentIds: ["b1"] });
    const [filteredFirst, filteredSecond] = latest.layout.annotations;
    expect(filteredFirst.bgcolor.slice(0, 7)).toBe(CLUSTER_COLORS[0]);
    expect(alphaOf(filteredFirst)).toBeLessThan(alphaOf(first));
    expect(filteredSecond.bgcolor).toBe(second.bgcolor);
  });

  it("長いラベルを、文字を落とさず枠の幅に収まる行に折り返す", () => {
    const japanese = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめも";
    const english = "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz";
    const linesOf = (label: string) => {
      show({ showClusterLabels: true, clusterList: [cluster("1_0", 1, "0", { label })] });
      return latest.layout.annotations[0].text.split("<br>");
    };
    const wide = linesOf(japanese);
    expect(wide.join("")).toBe(japanese);
    // 枠の幅 228px に 14px の全角文字は 16 文字まで
    expect(wide.map((line) => line.length)).toEqual([16, 16, 3]);
    const narrow = linesOf(english);
    expect(narrow.join("")).toBe(english);
    expect(narrow[0].length).toBeGreaterThan(wide[0].length);
    expect(linesOf("短い")).toEqual(["短い"]);
  });

  it("輪郭は表示中の階層の全グループに描き、非表示にすると消す", () => {
    const square = (prefix: string, left: number, id: string) =>
      [
        [0, 0],
        [2, 0],
        [2, 2],
        [0, 2],
      ].map(([x, y], i) => arg(`${prefix}${i}`, left + x, y, [id]));
    const update = show({
      argumentList: [...square("a", 0, "1_0"), ...square("b", 10, "1_1")],
      showConvexHull: true,
    });
    const outlines = () => latest.data.filter((trace) => trace.mode === "lines");
    expect(outlines().map((trace) => trace.text)).toEqual(["名前-1_0", "名前-1_1"]);
    expect(Math.max(...outlines()[0].x)).toBe(2);
    expect(Math.min(...outlines()[1].x)).toBe(10);

    // 重なるグループは、既定で切り分けた輪郭になる。切り分けない指定（null）では元の凸包のまま
    update({ argumentList: [...square("a", 0, "1_0"), ...square("b", 1, "1_1")] });
    expect(latest.layout.shapes.length).toBeGreaterThan(0);
    update({ argumentList: [...square("a", 0, "1_0"), ...square("b", 1, "1_1")], outlineClipper: null });
    expect(latest.layout.shapes).toEqual([]);
    expect(outlines()).toHaveLength(2);

    update({ showConvexHull: false });
    expect(outlines()).toEqual([]);
    expect(latest.layout.shapes).toEqual([]);
  });

  it("外部サービスへの送信ボタンを出さず、操作バーを表示言語に合わせる", async () => {
    window.history.replaceState(null, "", "/report?lang=en");
    try {
      await act(async () => {
        render(
          <Provider>
            <LanguageProvider>
              <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} />
            </LanguageProvider>
          </Provider>,
        );
      });
      expect(latest.config).toMatchObject({ showSendToCloud: false, scrollZoom: true, locale: "en" });
      // フィルタを変えてもズームした位置を保つ
      expect(latest.layout.uirevision).toBeTruthy();
    } finally {
      // LanguageProvider が保存した表示言語も戻す
      window.localStorage.clear();
      window.history.replaceState(null, "", "/");
    }
  });
});
