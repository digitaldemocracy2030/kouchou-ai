export type Meta = {
  isDefault: boolean; // デフォルトのメタデータかどうか
  // API は custom/metadata.json に無い項目を null で返すため、文字列項目は null・未定義もありうる
  reporter?: string | null; // レポート作成者名
  message?: string | null; // レポート作成者からのメッセージ
  webLink?: string; // レポート作成者URL
  privacyLink?: string; // プライバシーポリシーURL
  termsLink?: string; // 利用規約URL
  brandColor?: string; // ブランドカラー
};

export enum ReportVisibility {
  PUBLIC = "public",
  PRIVATE = "private",
  UNLISTED = "unlisted",
}

export type Report = {
  slug: string;
  status: string;
  title: string;
  description: string;
  isPubcom: boolean;
  visibility: ReportVisibility;
  createdAt?: string; // 作成日時（ISO形式の文字列）
};

// ============================================================================
// 可視化設定
// ============================================================================

export type ChartType =
  | "scatterAll"
  | "scatterDetail"
  | "scatterDensity"
  | "treemap"
  | "hierarchyList"
  | "opposition"
  | (string & {});

export type ScatterDensityParams = {
  maxDensity?: number;
  minValue?: number;
};

export type DisplayParams = {
  showClusterLabels?: boolean;
  scatterDensity?: ScatterDensityParams;
};

/**
 * レポート表示設定
 * 管理者がカスタマイズ可能な可視化オプション
 */
export type ReportDisplayConfig = {
  version: string;
  enabledCharts: ChartType[];
  /** null は指定なし。画面の幅などから選ぶ */
  defaultChart?: ChartType | null;
  chartOrder?: ChartType[];
  params?: DisplayParams;
  updatedAt?: string;
  updatedBy?: string;
};

// ============================================================================
// Result
// ============================================================================

export type Result = {
  schema_version?: number; // 公開用レポート結果の契約の版（docs/development/public-result.md）
  arguments: Argument[]; // 抽出された意見のリスト
  clusters: Cluster[]; // クラスタ情報
  comments: Comments; // コメント情報
  // biome-ignore lint/suspicious/noExplicitAny:
  propertyMap: Record<string, any>; // プロパティマッピング情報
  translations?: ReportTranslations; // 翻訳情報（言語コードごと。無い・空なら元の言語だけ表示する）
  overview: string; // 解析概要
  config: Config; // 設定情報
  comment_num?: number; // 入力コメント数（旧形式のレポートでは無い。表示は getCommentNum を通す）
  filteredArgumentIds?: string[]; // フィルターに一致した引数IDのリスト（グレーアウト表示の制御に使用）
  visibility?: ReportVisibility; // レポートの可視性設定
  visualizationConfig?: ReportDisplayConfig; // 可視化設定（存在する場合）
  opposition_axes?: OppositionAxis[]; // 公開用に事前計算した対立軸（省略可）
};

export type OppositionAxis = {
  id: string;
  cluster_id: string;
  name: string;
  left_pole: string;
  right_pole: string;
  /** 意見 ID → 立場（1～6）、該当なし（null）。キーのない意見は未採点 */
  scores: Record<string, number | null>;
  agreements?: string[];
  conflicts?: string[];
};

export type Argument = {
  arg_id: string; // 意見の識別子
  argument: string; // 意見の内容
  comment_id: string | number; // 公開時は文字列。旧入力では数値のことがある
  comment_ids?: string[];
  x: number; // X 座標（データの位置情報）
  y: number; // Y 座標（データの位置情報）
  p: number; // 追加情報（数値）
  cluster_ids: string[]; // 属するクラスタの ID リスト
  attributes?: Record<string, string | number>; // 属性情報
  url?: string; // ソースURL（optional）
};

export type Cluster = {
  level: number; // クラスタの階層レベル
  id: string; // クラスタの識別子
  label: string; // クラスタの名前
  takeaway: string; // クラスタの要約
  value: number; // クラスタのサイズ・スコア
  parent: string; // 親クラスタの ID（ルートは空文字）
  density_rank_percentile: number; // 密度ランクのパーセンタイル
  allFiltered?: boolean; // フィルターの結果、すべての要素が除外された場合にtrue
  filtered?: boolean; // フィルター対象外の場合にtrue（TreemapChartで使用）
};

/**
 * レポート本文の翻訳。キーは言語コード（"en", "ko" など）。
 * 各フィールドは省略可能で、無い文言は元の言語で表示する。
 * 旧形式（元の文字列 → 訳文の辞書）も lib/i18n/translateResult.ts が読む。
 */
export type ReportTranslation = {
  clusters?: Record<string, { label?: string; takeaway?: string }>; // クラスタID → 訳
  overview?: string; // 概要の訳
  question?: string; // 問いの訳
  intro?: string; // イントロの訳
  arguments?: Record<string, string>; // 意見ID → 訳（省略可。費用が大きいので既定では生成しない）
  meta?: Record<string, unknown>; // 生成に使ったモデル等（表示には使わない）
};

export type ReportTranslations = Record<string, ReportTranslation | Record<string, string>>;

export type PlotlyLocale = {
  moduleType: "locale";
  name: string;
  dictionary: Record<string, string>;
  format: {
    days: string[];
    shortDays: string[];
    months: string[];
    shortMonths: string[];
    date: string;
  };
};

/** @deprecated PlotlyLocale を使う */
export type JaLocaleType = PlotlyLocale;

export type Comments = Record<string, { comment: string }>; // コメントIDをキーに持つオブジェクト

/**
 * 公開 API が返す config。公開用レポート結果（public_result.json）の契約にある、表示に使う項目だけ。
 * name / input / output_dir / status / previous、hide_original_comments_where、replacements などは含まれない。
 * 契約: docs/development/public-result.md
 */
export type Config = {
  question: string; // AIに関する問い
  model: string; // 使用するモデル名
  provider?: string; // LLM プロバイダ（openai / azure / gemini / openrouter / local）。古いレポートには無い
  intro: string; // イントロダクションの説明文
  is_embedded_at_local: boolean; // ローカルで埋め込みを生成するかどうか
  // 分析の方式。"hierarchical"（既定）か "llm_grouping"（LLM 直接グルーピング）。古いレポートには無い。
  // "llm_grouping" のクラスタの density_rank_percentile は、密度ではなく件数の順位（#1427）
  analysis_mode?: string | null;
  enable_source_link?: boolean; // ソースリンク機能を有効にするかどうか
  enable_original_comments?: boolean; // 元コメント本文を公開レポートに含めるかどうか（true のとき comments に本文が入る）
  extraction: {
    workers: number; // 並列処理数
    limit: number; // データ抽出の上限数
    properties: string[] | string; // 含めるプロパティのリスト（配列 or 文字列）
    categories: Record<string, Record<string, string>>; // 分類情報
    category_batch_size: number; // カテゴリ処理のバッチサイズ
    source_code: string; // 実行するスクリプトのコード
    prompt: string; // LLM に渡すプロンプト
    model: string; // 使用するモデル名
  };
  hierarchical_clustering: {
    cluster_nums: number[]; // クラスタ数のリスト
    source_code: string; // クラスタリングのスクリプト
  };
  embedding: {
    model: string; // 使用する埋め込みモデル
    source_code: string; // 埋め込みを生成するスクリプト
  };
  hierarchical_initial_labelling: {
    workers: number; // 並列処理数
    source_code: string; // 初期ラベリングスクリプト
    prompt: string; // LLM のプロンプト
    model: string; // 使用するモデル
  };
  hierarchical_merge_labelling: {
    workers: number; // 並列処理数
    source_code: string; // マージラベリングスクリプト
    prompt: string; // LLM のプロンプト
    model: string; // 使用するモデル
  };
  hierarchical_overview: {
    source_code: string; // 概要生成スクリプト
    prompt: string; // LLM のプロンプト
    model: string; // 使用するモデル
  };
  hierarchical_aggregation: {
    source_code: string; // 集約スクリプト
  };
  hierarchical_visualization: {
    source_code: string; // 可視化スクリプト
  };
  opinion_classification?: {
    enabled?: boolean; // 意見の分類ラベルを付けたかどうか
    labels?: (string | { id: string; name: string; includes: string; excludes?: string })[] | null; // 既定ラベルの ID か利用者定義のラベル。省略時は既定ラベル
  };
  plan?: {
    step: string; // ステップ名
    run: boolean | string; // 実行すべきか（真偽値 or 文字列）
    reason: string; // 実行理由
  }[];
};
