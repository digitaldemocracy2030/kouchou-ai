import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import type { Result } from "@/type";
import { render, screen } from "@testing-library/react";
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
});
