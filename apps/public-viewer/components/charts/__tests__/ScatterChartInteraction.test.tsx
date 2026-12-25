import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import type { Argument, Cluster, Config } from "@/type";
import { act, render, screen } from "@testing-library/react";
import type { PlotMouseEvent } from "plotly.js";
import { ScatterChart, avoidModeBarCoveringShrinkButton } from "../ScatterChart";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

type ChartProps = {
  layout: { width?: number; height?: number; annotations: { text: string }[] };
  onClick: (event: PlotMouseEvent) => void;
  onUpdate: (figure: unknown, graphDiv?: HTMLElement) => void;
};

// Plotly を実描画せず、ハンドラを捕まえる。ラベルは Plotly と同じく g.annotation を順に並べる
let latest: ChartProps;
jest.mock("../ChartCore", () => ({
  ChartCore: (props: ChartProps) => {
    latest = props;
    return (
      <svg>
        <title>chart</title>
        {props.layout.annotations.map((note) => (
          <g key={note.text} className="annotation" data-testid={note.text} />
        ))}
      </svg>
    );
  },
}));

// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

// ツールチップは、開いたときの中身を常に出す
jest.mock("@/components/ui/tooltip", () => ({
  Tooltip: ({ content, children }: { content: React.ReactNode; children: React.ReactNode }) => (
    <>
      {children}
      <div data-testid="hint">{content}</div>
    </>
  ),
}));

const cluster = (id: string, label: string): Cluster => ({
  id,
  level: 1,
  label,
  takeaway: "",
  value: 1,
  parent: "0",
  density_rank_percentile: 0.1,
});
const arg = (id: string, clusterId: string, url?: string): Argument => ({
  arg_id: id,
  argument: id,
  comment_id: 0,
  x: 1,
  y: 1,
  p: 0,
  cluster_ids: [clusterId],
  url,
});
const clusters = [cluster("g1", "交通"), cluster("g2", "医療")];
const args = [arg("a1", "g1", "https://example.test/a1"), arg("a2", "g2", "https://example.test/a2"), arg("a3", "g2")];
const sourceLinkOn = { enable_source_link: true } as Config;

const chart = (props: Partial<React.ComponentProps<typeof ScatterChart>> = {}) => (
  <Provider>
    <ScatterChart clusterList={clusters} argumentList={args} targetLevel={1} showClusterLabels {...props} />
  </Provider>
);
const click = (customdata?: object) => latest.onClick({ points: [{ customdata }] } as unknown as PlotMouseEvent);

describe("ScatterChart の点のクリック", () => {
  let open: jest.SpyInstance;
  let log: jest.SpyInstance;
  beforeEach(() => {
    open = jest.spyOn(window, "open").mockImplementation(() => null);
    log = jest.spyOn(console, "log").mockImplementation(() => {});
  });
  afterEach(() => {
    open.mockRestore();
    log.mockRestore();
  });

  it("出典リンクが無効のレポートでは、出典があっても開かず、グループの選択だけを伝える", () => {
    const onSelectCluster = jest.fn();
    render(chart({ config: { enable_source_link: false } as Config, onSelectCluster }));
    click({ arg_id: "a1", url: "https://example.test/a1", cluster_id: "g1" });
    expect(open).not.toHaveBeenCalled();
    expect(onSelectCluster).toHaveBeenCalledWith("g1");
  });

  it("点に出典が埋め込まれていなければ、同じ ID の意見の出典を開く", () => {
    render(chart({ config: sourceLinkOn }));
    click({ arg_id: "a2", cluster_id: "g2" });
    expect(open.mock.calls).toEqual([["https://example.test/a2", "_blank", "noopener,noreferrer"]]);
  });

  it("出典の無い意見や、意見でない場所のクリックでは何も開かず、選択もしない", () => {
    const onSelectCluster = jest.fn();
    render(chart({ config: sourceLinkOn, onSelectCluster }));
    click({ arg_id: "a3" });
    click({ arg_id: "unknown" });
    click(undefined);
    expect(() => latest.onClick({} as PlotMouseEvent)).not.toThrow();
    expect(open).not.toHaveBeenCalled();
    expect(onSelectCluster).not.toHaveBeenCalled();
  });

  it("前後に空白の付いた出典は、空白を除いて開く", () => {
    render(chart({ config: sourceLinkOn }));
    click({ arg_id: "a1", url: "  https://example.test/a1\n", cluster_id: "g1" });
    expect(open).toHaveBeenCalledWith("https://example.test/a1", "_blank", "noopener,noreferrer");
  });

  it.each(["https://user@/x", "https://:8443/x"])("ホスト名の無い出典 (%s) は開かない", (url) => {
    render(chart({ config: sourceLinkOn }));
    click({ arg_id: "a1", url, cluster_id: "g1" });
    expect(open).not.toHaveBeenCalled();
  });
});

describe("ScatterChart のホバー", () => {
  /** Plotly の graph div の代わり。登録中のリスナーだけを呼ぶ */
  function graphDiv() {
    const listeners = new Map<string, Set<(data: unknown) => void>>();
    const of = (event: string) => listeners.get(event) ?? new Set();
    return Object.assign(document.createElement("div"), {
      on: (event: string, handler: (data: unknown) => void) => {
        listeners.set(event, of(event).add(handler));
      },
      removeListener: (event: string, handler: (data: unknown) => void) => {
        of(event).delete(handler);
      },
      fire: (event: string, data?: unknown) => {
        for (const handler of of(event)) handler(data);
      },
      count: () => of("plotly_hover").size + of("plotly_unhover").size,
    });
  }
  const over = (id: string) => ({ points: [{ customdata: { arg_id: id } }] });
  const opacity = (label: string) => screen.getByTestId(label).style.opacity;

  beforeEach(() => jest.useFakeTimers());
  afterEach(() => {
    jest.clearAllTimers();
    jest.useRealTimers();
  });

  it("隠したラベルを、点から離れた後に戻す。すぐ別の点へ移ったときは戻さない", () => {
    const onHover = jest.fn();
    render(chart({ onHover }));
    const gd = graphDiv();
    latest.onUpdate({}, gd);

    gd.fire("plotly_hover", over("a1"));
    expect([opacity("交通"), opacity("医療")]).toEqual(["0", "1"]);
    expect(onHover).toHaveBeenCalledTimes(1);

    gd.fire("plotly_unhover");
    gd.fire("plotly_hover", over("a2"));
    jest.advanceTimersByTime(1000);
    expect([opacity("交通"), opacity("医療")]).toEqual(["1", "0"]);

    gd.fire("plotly_unhover");
    gd.fire("plotly_unhover");
    jest.advanceTimersByTime(1000);
    expect([opacity("交通"), opacity("医療")]).toEqual(["1", "1"]);
  });

  it("意見でない点のホバーでは、ラベルを変えず例外も出さない", () => {
    render(chart());
    const gd = graphDiv();
    latest.onUpdate({}, gd);
    for (const data of [undefined, {}, { points: [] }, { points: [{}] }, over("unknown")]) {
      expect(() => gd.fire("plotly_hover", data)).not.toThrow();
    }
    expect(opacity("交通")).not.toBe("0");
    expect(opacity("医療")).not.toBe("0");
  });

  it("描き直しのたびにリスナーを増やさず、図が差し替わったら付け替え、閉じたら外す", () => {
    const { unmount } = render(chart());
    const first = graphDiv();
    latest.onUpdate({}, first);
    latest.onUpdate({}, first);
    expect(first.count()).toBe(2);

    const second = graphDiv();
    latest.onUpdate({}, second);
    expect(first.count()).toBe(0);
    expect(second.count()).toBe(2);

    second.fire("plotly_unhover");
    unmount();
    expect(second.count()).toBe(0);
    expect(jest.getTimerCount()).toBe(0);
  });
});

describe("ScatterChart の描画領域の追従", () => {
  const original = globalThis.ResizeObserver;
  afterEach(() => {
    globalThis.ResizeObserver = original;
  });

  it("領域の大きさが変わったら図の大きさを合わせ、つぶれた大きさは使わず、閉じたら監視をやめる", () => {
    const observers: { notify: (width: number, height: number) => void; active: Element[] }[] = [];
    globalThis.ResizeObserver = class {
      private entry: (typeof observers)[number];
      constructor(callback: ResizeObserverCallback) {
        this.entry = {
          active: [],
          notify: (width, height) =>
            callback([{ contentRect: { width, height } } as ResizeObserverEntry], this as unknown as ResizeObserver),
        };
        observers.push(this.entry);
      }
      observe(element: Element) {
        this.entry.active.push(element);
      }
      unobserve() {}
      disconnect() {
        this.entry.active = [];
      }
    } as unknown as typeof ResizeObserver;

    const { unmount } = render(chart());
    // 図を含む要素を見ている監視だけを対象にする
    const svg = screen.getByTitle("chart").closest("svg");
    const observer = observers.find((item) => item.active.some((element) => element.contains(svg)));
    if (!observer) throw new Error("描画領域を監視していない");
    const size = () => [latest.layout.width, latest.layout.height];

    act(() => observer.notify(640.4, 479.6));
    expect(size()).toEqual([640, 480]);
    act(() => observer.notify(640, 300));
    expect(size()).toEqual([640, 300]);
    act(() => observer.notify(800, 300));
    expect(size()).toEqual([800, 300]);
    act(() => observer.notify(0, 300));
    act(() => observer.notify(800, 0));
    expect(size()).toEqual([800, 300]);

    unmount();
    expect(observer.active).toEqual([]);
  });
});

describe("ScatterChart の操作の案内", () => {
  const selectHint = /そのグループの説明を表示/;

  it("グループを選べる通常表示でだけ、点のクリックでグループの説明が出ると案内する", () => {
    const { rerender } = render(chart({ onSelectCluster: jest.fn() }));
    expect(screen.getByTestId("hint")).toHaveTextContent(selectHint);
    rerender(chart({ onSelectCluster: jest.fn(), isFullscreen: true }));
    expect(screen.getByTestId("hint")).not.toHaveTextContent(selectHint);
    rerender(chart());
    expect(screen.getByTestId("hint")).not.toHaveTextContent(selectHint);
  });

  it("元コメントの案内は、公開が有効なレポートでだけ出す", () => {
    const comments = { "0": { comment: "本文" } };
    const { rerender } = render(chart({ comments, config: { enable_original_comments: true } as Config }));
    expect(screen.getByTestId("hint")).toHaveTextContent(/元コメントの本文も表示/);
    rerender(chart({ comments, config: { enable_original_comments: false } as Config }));
    expect(screen.getByTestId("hint")).not.toHaveTextContent(/元コメントの本文も表示/);
  });
});

describe("操作バーと全画面終了ボタンの重なり", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });
  const rect = (left: number, top: number, right: number, bottom: number) => () =>
    ({ left, top, right, bottom }) as DOMRect;

  it("図を描き直したら、操作バーを全画面終了ボタンの下へずらす", () => {
    render(chart({ isFullscreen: true }));
    document.body.insertAdjacentHTML(
      "beforeend",
      `<div class="modebar-container"><div class="modebar"></div></div><div id="fullScreenButtons"></div>`,
    );
    const container = document.querySelector(".modebar-container") as HTMLElement;
    (container.children[0] as HTMLElement).getBoundingClientRect = rect(100, 0, 200, 20);
    (document.getElementById("fullScreenButtons") as HTMLElement).getBoundingClientRect = rect(110, 5, 190, 25);
    latest.onUpdate({});
    // 操作バーの新しい上端が、ボタンの下端（25）より下になる
    expect(Number.parseInt(container.style.top)).toBeGreaterThan(25);
  });

  it.each([
    ["下", rect(110, 60, 190, 80), "10px"],
    ["上", rect(110, 0, 190, 20), "10px"],
    ["右", rect(210, 35, 290, 45), "10px"],
    ["左", rect(0, 35, 90, 45), "10px"],
    // 重なるときは、ボタンの下端（45）と操作バーの上端（30）の差と余白 10 だけ下げる
    ["同じ場所", rect(110, 35, 190, 45), "35px"],
  ])("ボタンが操作バーの%sにあるときの位置", (_, buttonRect, expected) => {
    document.body.innerHTML = `
      <div class="modebar-container" style="top: 10px;"><div class="modebar"></div></div>
      <div id="fullScreenButtons"></div>`;
    const container = document.querySelector(".modebar-container") as HTMLElement;
    (container.children[0] as HTMLElement).getBoundingClientRect = rect(100, 30, 200, 50);
    (document.getElementById("fullScreenButtons") as HTMLElement).getBoundingClientRect = buttonRect;
    avoidModeBarCoveringShrinkButton(container);
    expect(container.style.top).toBe(expected);
  });
});
