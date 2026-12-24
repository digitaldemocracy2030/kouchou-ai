/**
 * 公開レポートで使える組み込みの表示。公開ビューアの既定の並び順でもある。
 *
 * 管理画面の選択肢・初期値と公開ビューアの既定値は、どちらもこの一覧から作る。
 * 別々に持つと、可視化設定を初めて保存したときに、一覧にない表示が公開画面から消える（#1312）。
 */
export const REPORT_CHART_IDS = [
  "scatterAll",
  "scatterDetail",
  "scatterDensity",
  "treemap",
  "hierarchyList",
  // 対立軸データ（opposition_axes）のないレポートでは、有効にしていても公開ビューアが表示しない
  "opposition",
] as const;

export type ReportChartId = (typeof REPORT_CHART_IDS)[number];
