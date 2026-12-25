import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import type { Result } from "@/type";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { Analysis } from "./Analysis";

const baseResult = {
  arguments: [
    { arg_id: "A1_0", argument: "公園を増やしてほしい", comment_id: "1", x: 0, y: 0, p: 0, cluster_ids: ["0", "1"] },
    { arg_id: "A2_0", argument: "道路を直してほしい", comment_id: "2", x: 1, y: 1, p: 0, cluster_ids: ["0", "1"] },
  ],
  clusters: [
    { level: 0, id: "0", label: "全体", takeaway: "", value: 2, parent: "", density_rank_percentile: 0 },
    { level: 1, id: "1", label: "まちづくり", takeaway: "説明", value: 2, parent: "0", density_rank_percentile: 0 },
  ],
  comments: {},
  propertyMap: {},
  overview: "概要",
  config: { question: "問い", intro: "" },
} as unknown as Result;

function renderAnalysis(result: Result) {
  return render(
    <Provider>
      <LanguageProvider>
        <Analysis result={result} />
      </LanguageProvider>
    </Provider>,
  );
}

afterEach(() => {
  // LanguageProvider が表示言語を保存・反映する先
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("Analysis", () => {
  it("入力コメント数があれば表示する", () => {
    renderAnalysis({ ...baseResult, comment_num: 1234 });
    expect(screen.getByText("1,234")).toBeInTheDocument();
    expect(screen.getByText("コメント数")).toBeInTheDocument();
  });

  it("comment_num の無い旧形式のレポートでも描画でき、コメント数の欄を出さない（#1275）", () => {
    renderAnalysis(baseResult);
    expect(screen.queryByText("コメント数")).not.toBeInTheDocument();
    // 抽出された意見の数など、ほかの件数は表示する
    expect(screen.getByText("抽出した意見数")).toBeInTheDocument();
  });

  it("意見グループの数を階層ごとに出す（階層が 1 つなら階層名を付けない）", () => {
    const cluster = (level: number, id: string) => ({ ...baseResult.clusters[1], level, id });
    const level1 = Array.from({ length: 5 }, (_, index) => cluster(1, `1_${index}`));
    const level2 = Array.from({ length: 27 }, (_, index) => cluster(2, `2_${index}`));
    const { unmount } = renderAnalysis({ ...baseResult, clusters: [...level1, ...level2] });
    // 階層名と件数の組み合わせが入れ替わっていないこと
    expect(document.body).toHaveTextContent(/第1階層\s*5\s*第2階層\s*27/);
    unmount();

    renderAnalysis({ ...baseResult, clusters: level1 });
    expect(screen.getByText("5")).toBeInTheDocument();
    expect(screen.queryByText(/第\d階層/)).not.toBeInTheDocument();
  });

  describe("分析手順", () => {
    // 手順ごとに違う値にして、取り違えが分かるようにする
    const step = (name: string) => ({
      source_code: `${name} のコード`,
      prompt: `${name} のプロンプト`,
      model: `${name}-model`,
    });
    const steps: [name: string, title: string, model: boolean, prompt: boolean][] = [
      ["extraction", "抽出", true, true],
      ["embedding", "埋め込み", true, false],
      ["hierarchical_clustering", "意見グループ化", false, false],
      ["hierarchical_initial_labelling", "初期ラベリング", true, true],
      ["hierarchical_merge_labelling", "統合ラベリング", true, true],
      ["hierarchical_overview", "要約", true, true],
      ["hierarchical_aggregation", "出力", false, false],
      ["hierarchical_visualization", "表示", false, false],
    ];
    const withPlan = (plan: string[] | undefined): Result =>
      ({
        ...baseResult,
        config: {
          ...baseResult.config,
          ...Object.fromEntries(steps.map(([name]) => [name, step(name)])),
          plan: plan?.map((name) => ({ step: name, run: true, reason: "" })),
        },
      }) as unknown as Result;

    async function click(button: HTMLElement) {
      fireEvent.click(button);
      await act(async () => {
        await new Promise((resolve) => setTimeout(resolve, 50));
      });
    }

    it.each(steps)("%s は、その手順のモデル・コード・プロンプトを出す", async (name, title, hasModel, hasPrompt) => {
      renderAnalysis(withPlan([name]));
      expect(screen.queryByRole("button", { name: "ソースコード" })).not.toBeInTheDocument();
      await click(screen.getAllByText("表示")[0]);
      expect(screen.getByText(hasModel ? `${title} (${name}-model)` : title)).toBeInTheDocument();
      // 記録に無いプロンプトの欄は出さない
      expect(screen.queryAllByRole("button", { name: "プロンプト" })).toHaveLength(hasPrompt ? 1 : 0);

      await click(screen.getByText(hasPrompt ? "プロンプト" : "ソースコード"));
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent(`${title} - ${name}`);
      expect(dialog).toHaveTextContent(hasPrompt ? `${name} のプロンプト` : `${name} のコード`);
    });

    it("コードを閉じてからプロンプトを開くと、中身が切り替わる", async () => {
      renderAnalysis(withPlan(["extraction", "hierarchical_overview"]));
      await click(screen.getAllByText("表示")[0]);
      await click(screen.getAllByText("ソースコード")[1]);
      expect(screen.getByRole("dialog")).toHaveTextContent("hierarchical_overview のコード");
      await click(within(screen.getByRole("dialog")).getByText("閉じる"));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      await click(screen.getAllByText("プロンプト")[0]);
      expect(screen.getByRole("dialog")).toHaveTextContent("extraction のプロンプト");
    });

    it("知らない手順が混ざった記録でも、ほかの手順を出す", async () => {
      renderAnalysis(withPlan(["future_step", "extraction"]));
      await click(screen.getAllByText("表示")[0]);
      expect(screen.getAllByRole("button", { name: "ソースコード" })).toHaveLength(1);
    });

    it.each([[undefined], [[]]])("手順の記録が無いレポート（%j）では、欄ごと出さない", (plan) => {
      renderAnalysis(withPlan(plan));
      expect(screen.queryByRole("button", { name: "表示" })).not.toBeInTheDocument();
    });
  });
});
