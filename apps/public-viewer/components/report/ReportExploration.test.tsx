import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import type { Argument, Result } from "@/type";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { ReportExploration } from "./ReportExploration";

type Trace = { x: number[]; y: number[]; name: string; marker: { color: string } };
let traces: Trace[] = [];
// Plotly は jsdom で描画できないので、グラフに渡された点と色だけを記録する
jest.mock("@/components/charts/ChartCore", () => ({
  ChartCore: ({ data }: { data: Trace[] }) => {
    traces = data;
    return <div data-testid="chart" />;
  },
}));

const opinion = (id: string, x: number, attributes?: Argument["attributes"]): Argument => ({
  arg_id: id,
  argument: `意見${id}`,
  comment_id: id,
  x,
  y: x * 2,
  p: 0,
  cluster_ids: ["0"],
  attributes,
});

// 座標では {a,b} と {c,d}、話題では {a,c} と {b,d}、理由では {a,d} と {b,c} に分かれる
const opinions = [
  opinion("a", 0, { 話題: "電車", 理由: "費用", stance_score: 0.9 }),
  opinion("b", 1, { 話題: "バス", 理由: "混雑", stance_score: -0.9 }),
  opinion("c", 100, { 話題: "電車", 理由: "混雑", stance_score: 0 }),
  opinion("d", 101, { 話題: "バス", 理由: "費用" }),
];

const makeResult = (args: Argument[], overrides: Partial<Result> = {}): Result => ({
  arguments: args,
  clusters: [],
  comments: {},
  propertyMap: {},
  overview: "",
  config: { question: "問い", intro: "" } as Result["config"],
  ...overrides,
});

async function renderAt(url: string, result: Result) {
  window.history.replaceState(null, "", url);
  const view = render(
    <Provider>
      <LanguageProvider>
        <ReportExploration result={result} />
      </LanguageProvider>
    </Provider>,
  );
  await act(async () => {});
  return view;
}

const openPanel = () => fireEvent.click(screen.getByRole("button", { name: "意見のグループを切り直す" }));
const slider = (name: string) => screen.getByLabelText(name) as HTMLInputElement;
const field = (name: string) => screen.getByLabelText(name) as HTMLSelectElement;
const shareLink = () => new URL((screen.getByLabelText("共有リンク") as HTMLInputElement).value);

/** 画面の一覧に出ているグループごとの意見（並びは問わない） */
const listedGroups = (container: HTMLElement) =>
  [...container.querySelectorAll("details")]
    .map((group) =>
      [...group.querySelectorAll("li")]
        .map((li) => li.textContent?.replace("意見", ""))
        .sort()
        .join(""),
    )
    .sort();

beforeEach(() => {
  traces = [];
});

afterEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("ReportExploration のグループの切り直し", () => {
  it("初めは閉じていて、開くと座標で分けたグループを、一覧と散布図に同じ内訳で出す", async () => {
    const { container } = await renderAt("/report/", makeResult(opinions));
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();

    openPanel();
    fireEvent.change(slider("グループ数"), { target: { value: "2" } });
    expect(listedGroups(container)).toEqual(["ab", "cd"]);
    expect(traces.map((trace) => [...trace.x].sort((a, b) => a - b))).toEqual([
      [0, 1],
      [100, 101],
    ]);
    for (const trace of traces) expect(trace.y).toEqual(trace.x.map((x) => x * 2));
    // 除いた意見も、足りないグループも無いので、その案内は出さない
    expect(screen.queryByText(/対象外です|区別できるグループ/)).not.toBeInTheDocument();
    expect(new Set(traces.map((trace) => trace.marker.color)).size).toBe(2);
    expect(traces.map((trace) => trace.name)).toEqual(
      [...container.querySelectorAll("summary")].map((summary) => summary.textContent?.replace(/^●\s*/, "")),
    );

    openPanel();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });

  it("話題・理由に列を選んで重みを上げると、選んだ列の値で分かれる", async () => {
    const { container } = await renderAt("/report/", makeResult(opinions));
    openPanel();
    fireEvent.change(slider("グループ数"), { target: { value: "2" } });
    expect(screen.queryByLabelText("話題の重み")).not.toBeInTheDocument();

    fireEvent.change(field("話題"), { target: { value: "話題" } });
    fireEvent.change(slider("話題の重み"), { target: { value: "10" } });
    expect(listedGroups(container)).toEqual(["ac", "bd"]);

    // 列を外すと、その重みも効かなくなる
    fireEvent.change(field("話題"), { target: { value: "" } });
    expect(listedGroups(container)).toEqual(["ab", "cd"]);

    fireEvent.change(field("理由"), { target: { value: "理由" } });
    fireEvent.change(slider("理由の重み"), { target: { value: "10" } });
    expect(listedGroups(container)).toEqual(["ad", "bc"]);
  });

  it("賛否の内訳は、0 と、スコアの無い意見（不明）を分けて数える", async () => {
    const args = [
      ...opinions,
      opinion("e", 50, { stance_score: 0.5 }),
      opinion("f", 51, { stance_score: 5 }),
      opinion("g", 52, { stance_score: 0.1 }),
      opinion("h", 53, { stance_score: 0 }),
    ];
    const { container } = await renderAt("/report/", makeResult(args));
    openPanel();
    fireEvent.change(slider("賛否の重み"), { target: { value: "3" } });
    expect(slider("賛否の重み").value).toBe("3");

    const totals = [0, 0, 0, 0];
    for (const text of container.textContent?.matchAll(
      /賛成寄り (\d+) ／ 賛否スコア 0 (\d+) ／ 反対寄り (\d+) ／ 不明 (\d+)/g,
    ) ?? []) {
      text.slice(1).forEach((count, index) => {
        totals[index] += Number(count);
      });
    }
    // 範囲外のスコア（5）は賛成に数えない
    expect(totals).toEqual([3, 2, 1, 2]);
  });

  it("座標の無い意見は件数を示して除き、属性も賛否も無いときは操作欄の代わりに案内を出す", async () => {
    const args = [opinion("a", 0), opinion("b", 1), opinion("c", Number.NaN)];
    const { container } = await renderAt("/report/", makeResult(args));
    openPanel();
    expect(screen.getByText("座標がない意見 1 件は対象外です。")).toBeInTheDocument();
    expect(listedGroups(container)).toEqual(["a", "b"]);
    expect(slider("グループ数").max).toBe("2");
    expect(screen.queryByLabelText("賛否の重み")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByText(/賛否スコアはありません/)).toBeInTheDocument();
    expect(screen.getByText(/文字列属性がありません/)).toBeInTheDocument();
  });

  it("同じ位置の意見ばかりで指定した数に分けられないときは、実際のグループ数を示す", async () => {
    await renderAt("/report/", makeResult([opinion("a", 0), opinion("b", 0), opinion("c", 5)]));
    openPanel();
    expect(slider("グループ数").value).toBe("3");
    expect(screen.getByText("区別できるグループは 2 個です。")).toBeInTheDocument();
  });

  it("座標のある意見が 2 件に満たなければ、グラフを出さず理由を示す", async () => {
    await renderAt("/report/", makeResult([opinion("a", 0), opinion("b", Number.NaN)]));
    openPanel();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
    expect(screen.getByText(/2件以上あるレポートで使えます/)).toBeInTheDocument();
  });
});

describe("ReportExploration の共有リンク", () => {
  it("作ったリンクを開くと同じ設定とグループを再現し、もとのクエリも残す", async () => {
    const first = await renderAt("/report/?lang=ja", makeResult(opinions));
    openPanel();
    fireEvent.change(slider("グループ数"), { target: { value: "3" } });
    fireEvent.change(slider("賛否の重み"), { target: { value: "2" } });
    fireEvent.change(field("話題"), { target: { value: "理由" } });
    fireEvent.change(slider("話題の重み"), { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: "この見方のリンクを作る" }));
    const url = shareLink();
    expect(url.searchParams.get("lang")).toBe("ja");
    // アドレスバーも同じリンクになる
    expect(window.location.href).toBe(url.href);
    const groups = listedGroups(first.container);
    first.unmount();

    const second = await renderAt(`${url.pathname}${url.search}${url.hash}`, makeResult(opinions));
    expect(slider("グループ数").value).toBe("3");
    expect(slider("賛否の重み").value).toBe("2");
    expect(field("話題").value).toBe("理由");
    expect(slider("話題の重み").value).toBe("9");
    expect(field("理由").value).toBe("");
    expect(listedGroups(second.container)).toEqual(groups);
    // リンク先の節へ移動していることが、キーボードと読み上げの利用者にも伝わる
    expect(screen.getByRole("heading", { name: "意見のグループを切り直す" })).toHaveFocus();
  });

  it("リンクを作った後に設定を変えたら、古い設定のリンクを画面に残さない", async () => {
    await renderAt("/report/", makeResult(opinions));
    openPanel();
    fireEvent.click(screen.getByRole("button", { name: "この見方のリンクを作る" }));
    expect(shareLink().searchParams.get("explore")).toBe("1");
    fireEvent.change(slider("賛否の重み"), { target: { value: "4" } });
    expect(screen.queryByLabelText("共有リンク")).not.toBeInTheDocument();
  });

  it("設定を既定に戻してリンクを作り直すと、前のリンクの設定は残らない", async () => {
    await renderAt("/report/?explore=1&stance=7&topicField=話題&topicWeight=4", makeResult(opinions));
    fireEvent.change(slider("賛否の重み"), { target: { value: "0" } });
    fireEvent.change(field("話題"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "この見方のリンクを作る" }));
    expect([...shareLink().searchParams.keys()].sort()).toEqual(["explore", "groups"]);
  });

  it("共有リンクでなければ、似た名前のクエリがあっても開かない", async () => {
    await renderAt("/report/?groups=3&stance=7", makeResult(opinions));
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });
});

describe("ReportExploration と、作成者のグラフの設定", () => {
  const withCharts = (enabledCharts: string[]) =>
    makeResult(opinions, { visualizationConfig: { version: "1", enabledCharts } as Result["visualizationConfig"] });

  it("散布図を出さない設定のレポートでは、共有リンクで開いても出さない", async () => {
    const { container } = await renderAt("/report/?explore=1", withCharts(["treemap"]));
    expect(within(container).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("chart")).not.toBeInTheDocument();
  });

  it.each(["scatterAll", "scatterDetail", "scatterDensity"])("%s だけを出す設定でも使える", async (chart) => {
    await renderAt("/report/?explore=1", withCharts(["treemap", chart]));
    expect(screen.getByTestId("chart")).toBeInTheDocument();
  });
});

it("話題・理由の選択肢には意見の分類ラベルの名前を出し、共有リンクには ID を入れる", async () => {
  const labelled = opinions.map((o, i) => ({ ...o, attributes: { safety: i % 2 ? "yes" : "no" } }));
  const config = {
    question: "問い",
    intro: "",
    opinion_classification: { enabled: true, labels: [{ id: "safety", name: "安全上の指摘", includes: "定義" }] },
  } as unknown as Result["config"];
  const { container } = await renderAt("/report/", makeResult(labelled, { config }));
  openPanel();
  const option = within(field("話題")).getByRole("option", { name: "安全上の指摘" });
  expect(option).toHaveValue("safety");

  fireEvent.change(field("話題"), { target: { value: "safety" } });
  fireEvent.change(slider("話題の重み"), { target: { value: "10" } });
  fireEvent.change(slider("グループ数"), { target: { value: "2" } });
  expect(listedGroups(container)).toEqual(["ac", "bd"]);
  fireEvent.click(screen.getByRole("button", { name: "この見方のリンクを作る" }));
  expect(shareLink().searchParams.get("topicField")).toBe("safety");
});
