// 属性フィルターのユーティリティ（型定義・フィルタロジック・メタデータ計算）
import type { Argument, Config } from "@/type";

// ============================================================================
// 型定義
// ============================================================================

export type AttributeFilters = Record<string, string[]>;
export type NumericRangeFilters = Record<string, [number, number]>;

export type AttributeMeta = {
  name: string;
  type: "numeric" | "categorical";
  values: string[];
  valueCounts: Record<string, number>;
  numericRange?: [number, number];
};

export type FilterParams = {
  attributeFilters: AttributeFilters;
  numericRanges: NumericRangeFilters;
  enabledRanges: Record<string, boolean>;
  includeEmptyValues: Record<string, boolean>;
  textSearch: string;
};

// ============================================================================
// フィルタロジック
// ============================================================================

/**
 * フィルタ条件がアクティブかどうかを判定する
 */
export function hasActiveFilters(params: FilterParams): boolean {
  return (
    Object.keys(params.attributeFilters).length > 0 ||
    Object.values(params.enabledRanges).some(Boolean) ||
    params.textSearch.trim() !== ""
  );
}

/**
 * フィルタ条件に合致する引数IDのリストを返す。
 * フィルタ条件が空の場合はundefinedを返す（全件表示）。
 */
export function filterArgumentIds(args: Argument[], params: FilterParams): string[] | undefined {
  if (!hasActiveFilters(params)) return undefined;

  const { attributeFilters, numericRanges, enabledRanges, includeEmptyValues, textSearch } = params;
  const searchLower = textSearch.trim().toLowerCase();

  return args
    .filter((arg) => {
      // テキスト検索
      if (searchLower && !arg.argument.toLowerCase().includes(searchLower)) {
        return false;
      }

      // 属性の空欄は入力経路によって attributes=null・値が null・"" のいずれかになる。
      // attributes=null も「全属性が空」として扱い、カテゴリ条件では不一致、
      // 数値条件では「空の値を含める」の設定に従う。
      const attrs = arg.attributes ?? {};

      // カテゴリフィルタ（属性間はAND、値間はOR）
      for (const [attr, values] of Object.entries(attributeFilters)) {
        if (values.length === 0) continue;
        const attrValue = String(attrs[attr] ?? "");
        if (!values.includes(attrValue)) return false;
      }

      // 数値レンジフィルタ
      for (const [attr, range] of Object.entries(numericRanges)) {
        if (!enabledRanges[attr]) continue;
        const rawValue = attrs[attr];
        const trimmed = rawValue == null ? "" : String(rawValue).trim();
        if (trimmed === "") {
          if (!includeEmptyValues[attr]) return false;
        } else {
          const numValue = Number(trimmed);
          if (Number.isNaN(numValue) || numValue < range[0] || numValue > range[1]) return false;
        }
      }

      return true;
    })
    .map((arg) => arg.arg_id);
}

/**
 * アクティブなフィルタ数を計算する
 */
export function countActiveFilters(params: FilterParams): number {
  const attrCount = new Set([
    ...Object.keys(params.attributeFilters),
    ...Object.keys(params.enabledRanges).filter((k) => params.enabledRanges[k]),
  ]).size;
  return attrCount + (params.textSearch.trim() !== "" ? 1 : 0);
}

// ============================================================================
// メタデータ計算
// ============================================================================

/**
 * 引数の属性情報からメタデータを計算する
 */
export function computeAttributeMetas(args: Argument[]): AttributeMeta[] {
  const attrMap: Record<
    string,
    {
      valueSet: Set<string>;
      valueCounts: Map<string, number>;
      isNumeric: boolean;
      min?: number;
      max?: number;
    }
  > = {};

  for (const arg of args) {
    if (!arg.attributes) continue;
    for (const [name, rawValue] of Object.entries(arg.attributes)) {
      const value = rawValue == null ? "" : String(rawValue);
      if (!attrMap[name]) {
        attrMap[name] = { valueSet: new Set(), valueCounts: new Map(), isNumeric: true };
      }
      const info = attrMap[name];
      info.valueSet.add(value);
      info.valueCounts.set(value, (info.valueCounts.get(value) ?? 0) + 1);
      if (value.trim() !== "") {
        const num = Number(value);
        if (Number.isNaN(num)) {
          info.isNumeric = false;
        } else if (info.isNumeric) {
          if (info.min === undefined || num < info.min) info.min = num;
          if (info.max === undefined || num > info.max) info.max = num;
        }
      }
    }
  }

  return Object.entries(attrMap).map(([name, info]) => {
    const values = Array.from(info.valueSet)
      .filter((v) => v !== "")
      .sort();
    const valueCounts: Record<string, number> = {};
    for (const v of values) valueCounts[v] = info.valueCounts.get(v) ?? 0;
    return {
      name,
      type: info.isNumeric ? "numeric" : "categorical",
      values,
      valueCounts,
      numericRange:
        info.isNumeric && values.length > 0 && info.min !== undefined && info.max !== undefined
          ? [info.min, info.max]
          : undefined,
    };
  });
}

// ============================================================================
// 表示名
// ============================================================================

/** analysis-core の opinion_labels.py にある既定ラベルの名前 */
const DEFAULT_LABEL_NAMES = new Map([
  ["hate_or_insult", "侮辱・ヘイト表現"],
  ["policy_proposal", "政策・制度への提案"],
]);

/** 意見の分類ラベルの ID → 名前。名前の分からない ID は入れない */
function opinionLabelNames(config: Config | undefined): Map<string, string> {
  const setting = config?.opinion_classification;
  if (setting?.enabled !== true) return new Map();
  const labels = setting.labels ?? [];
  if (!Array.isArray(labels)) return new Map();
  if (labels.length === 0) return DEFAULT_LABEL_NAMES;

  const names = new Map<string, string>();
  for (const label of labels) {
    if (typeof label === "string") {
      const name = DEFAULT_LABEL_NAMES.get(label.trim());
      if (name) names.set(label.trim(), name);
    } else if (typeof label?.id === "string" && typeof label.name === "string" && label.name.trim()) {
      names.set(label.id.trim(), label.name.trim());
    }
  }
  return names;
}

/**
 * 属性名 → 画面に出す名前。意見の分類ラベルは ID が属性名になっているので、ラベルの名前に置き換える。
 * 置き換えた名前がほかの属性と重なるときは「名前（ID）」にして区別する。
 */
export function getAttributeDisplayNames(attributeNames: string[], config: Config | undefined): Map<string, string> {
  const labelNames = opinionLabelNames(config);
  const shown = attributeNames.map((name) => labelNames.get(name) ?? name);
  return new Map(
    attributeNames.map((name, i) => {
      const duplicated = shown.some((other, j) => j !== i && other === shown[i]);
      return [name, duplicated && shown[i] !== name ? `${shown[i]}（${name}）` : shown[i]];
    }),
  );
}
