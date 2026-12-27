export type Meta = {
  isDefault: boolean; // デフォルトのメタデータかどうか
  reporter: string; // レポート作成者名
  message: string; // レポート作成者からのメッセージ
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

// report
type ReportStatus = "ready" | "processing" | "error";

type ReportBase = {
  slug: string;
  status: ReportStatus;
  title: string;
  description: string;
  isPubcom: boolean;
  visibility: ReportVisibility;
  createdAt?: string; // 作成日時（ISO形式の文字列）
  tokenUsage?: number; // トークン使用量（合計）
  tokenUsageInput?: number; // 入力トークン使用量
  tokenUsageOutput?: number; // 出力トークン使用量
  estimatedCost?: number | null; // 推定コスト（USD）
  provider?: string; // LLMプロバイダー
  model?: string; // LLMモデル
};

type ReadyReport = ReportBase & {
  status: "ready";
  analysis: {
    commentNum: number;
    argumentsNum: number;
    clusterNum: number;
  };
};

type ProcessingOrErrorReport = ReportBase & {
  status: "processing" | "error";
};

export type Report = ReadyReport | ProcessingOrErrorReport;

// ============================================================================
// 可視化設定
// ============================================================================

export type ChartType = "scatterAll" | "scatterDensity" | "treemap" | "hierarchyList" | (string & {});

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
  /** null は指定なし。公開ビューアが画面の幅などから選ぶ */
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
  arguments: Argument[]; // 抽出された意見のリスト
  clusters: Cluster[]; // クラスタ情報
  comments: Comments; // コメント情報
  // biome-ignore lint/suspicious/noExplicitAny:
  propertyMap: Record<string, any>; // プロパティマッピング情報
  // biome-ignore lint/suspicious/noExplicitAny:
  translations: Record<string, any>; // 翻訳情報
  overview: string; // 解析概要
  config: Config; // 設定情報
  visualizationConfig?: ReportDisplayConfig; // 可視化設定（存在する場合）
};

type Argument = {
  arg_id: string; // 意見の識別子
  argument: string; // 意見の内容
  comment_id: string | number; // 公開時は文字列。旧入力では数値のことがある
  comment_ids?: string[];
  x: number; // X 座標（データの位置情報）
  y: number; // Y 座標（データの位置情報）
  p: number; // 追加情報（数値）
  cluster_ids: string[]; // 属するクラスタの ID リスト
};

export type Cluster = {
  level: number; // クラスタの階層レベル
  id: string; // クラスタの識別子
  label: string; // クラスタの名前
  takeaway: string; // クラスタの要約
  value: number; // クラスタのサイズ・スコア
  parent: string; // 親クラスタの ID（ルートは空文字）
};

type Comments = Record<string, { comment: string }>; // コメントIDをキーに持つオブジェクト

type Config = {
  name: string; // 設定の名前
  question: string; // AIに関する問い
  input: string; // 入力データの識別子
  model: string; // 使用するモデル名
  intro: string; // イントロダクションの説明文
  output_dir: string; // 結果の出力ディレクトリ名
  previous?: Config; // 過去の設定情報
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
    hide_original_comments_where?: Record<string, string[]>; // 元コメントの本文を隠す条件
    hidden_properties?: Record<string, string[]>; // 上の旧名（以前の結果ファイル）
    source_code: string; // 集約スクリプト
  };
  hierarchical_visualization: {
    replacements: Record<string, string[]>;
    source_code: string; // 集約スクリプト
  };
  plan: {
    step: string; // ステップ名
    run: boolean | string; // 実行すべきか（真偽値 or 文字列）
    reason: string; // 実行理由
  }[];
  status:
    | string
    | {
        status: string; // 現在の処理ステータス
        start_time: string; // 開始時刻
        completed_jobs: {
          step: string;
          completed: string;
          duration: number | string;
          params: {
            workers: number; // 並列処理数
            limit?: number | string;
            properties?: string[] | string;
            categories?: Record<string, Record<string, string>>;
            category_batch_size: number;
            source_code: string;
            prompt: string;
            model: string;
          };
        }[]; // 完了したジョブのリスト
        lock_until: string; // ロック解除予定時刻
        current_job: string; // 現在のジョブ名
        current_job_started: string; // 現在のジョブの開始時刻
      };
};

// APIレスポンス用のクラスタ型
export type ClusterResponse = {
  level: number;
  id: string;
  label: string;
  description: string;
  value: number;
  parent: string | null;
  density: number | null;
  density_rank: number | null;
  density_rank_percentile: number | null;
};

// クラスタ更新用の型
export type ClusterUpdate = {
  id: string;
  label: string;
  description: string;
};

// ============================================================================
// 入力プラグイン
// ============================================================================

/**
 * プラグイン設定項目
 * プラグインが必要とする設定（環境変数など）を定義
 */
export type PluginSetting = {
  key: string; // 環境変数名 (e.g., "YOUTUBE_API_KEY")
  label: string; // UI表示用ラベル
  description: string; // 設定の説明
  type: "string" | "secret" | "integer" | "boolean" | "url";
  required: boolean;
  isConfigured: boolean; // 設定済みかどうか
};

/**
 * プラグインマニフェスト
 * プラグインのメタデータと状態
 */
export type PluginManifest = {
  id: string; // プラグインID (e.g., "youtube")
  name: string; // 表示名
  description: string; // 説明
  version: string; // バージョン
  icon: string | null; // アイコン識別子
  placeholder: string; // URL入力フィールドのプレースホルダー
  enabledByDefault: boolean; // デフォルトで有効か
  isEnabled: boolean; // 明示的に有効化されているか
  isAvailable: boolean; // 利用可能か（有効化されていて設定済みか）
  missingSettings: string[]; // 不足している設定のエラーメッセージ
  settings: PluginSetting[]; // 必要な設定一覧
};

/**
 * プラグインからのインポート結果
 */
export type PluginImportResult = {
  success: boolean;
  filePath: string | null;
  commentCount: number;
  comments: Record<string, unknown>[];
  error: string | null;
};

/**
 * プラグインからのプレビュー結果
 */
export type PluginPreviewResult = {
  success: boolean;
  comments: Record<string, unknown>[];
  totalCount: number;
  error: string | null;
};
