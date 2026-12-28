import type { Argument, Config } from "@/type";
import { type FilterParams, filterArgumentIds, getAttributeDisplayNames } from "./attributeFilterUtils";

// 空欄の属性の表し方は入力経路で異なる。
// - スプレッドシート取り込み・CLI の CSV: 属性列が全部空欄の回答は attributes=null、一部だけ空欄なら値が null
// - admin の CSV アップロード: 空欄は "" のまま残る
// どの表し方でもフィルタ結果が同じになることを確かめる。
const mk = (id: string, text: string, attributes: Record<string, string | null> | null): Argument =>
  ({
    arg_id: id,
    argument: text,
    comment_id: 0,
    x: 0,
    y: 0,
    p: 0,
    cluster_ids: ["0", "1_0"],
    attributes,
  }) as unknown as Argument;

const args: Argument[] = [
  mk("A1", "子育て支援を増やしてほしい", { age: "25", gender: "女性" }),
  mk("A2", "子育て支援を増やしてほしい", { age: null, gender: "男性" }), // 年齢だけ空欄（null）
  mk("A3", "子育て支援を増やしてほしい", null), // 属性を全部空欄（null）
  mk("A4", "子育て支援を増やしてほしい", { age: "", gender: "" }), // 属性を全部空欄（""）
  mk("A5", "道路を直してほしい", { age: "28", gender: "女性" }),
];

const base: FilterParams = {
  attributeFilters: {},
  numericRanges: {},
  enabledRanges: {},
  includeEmptyValues: {},
  textSearch: "",
};

describe("filterArgumentIds", () => {
  it("フィルタ条件が無ければ undefined（全件表示）", () => {
    expect(filterArgumentIds(args, base)).toBeUndefined();
  });

  it("テキスト検索だけなら、属性の有無にかかわらず本文で判定する", () => {
    expect(filterArgumentIds(args, { ...base, textSearch: "子育て" })).toEqual(["A1", "A2", "A3", "A4"]);
  });

  it('カテゴリ条件だけ: 属性が空（null / ""）の意見は一致しない', () => {
    expect(filterArgumentIds(args, { ...base, attributeFilters: { gender: ["女性"] } })).toEqual(["A1", "A5"]);
  });

  it("カテゴリ条件 + テキスト検索: attributes=null の意見も属性の条件で除外される", () => {
    expect(filterArgumentIds(args, { ...base, attributeFilters: { gender: ["女性"] }, textSearch: "子育て" })).toEqual([
      "A1",
    ]);
  });

  it("数値範囲だけ: 空の値は除外される", () => {
    expect(
      filterArgumentIds(args, { ...base, numericRanges: { age: [20, 30] }, enabledRanges: { age: true } }),
    ).toEqual(["A1", "A5"]);
  });

  it("数値範囲 + テキスト検索: attributes=null の意見も範囲の条件で除外される", () => {
    expect(
      filterArgumentIds(args, {
        ...base,
        numericRanges: { age: [20, 30] },
        enabledRanges: { age: true },
        textSearch: "子育て",
      }),
    ).toEqual(["A1"]);
  });

  it('数値範囲 + 空の値を含める: null・""・attributes=null を同じく空として含める', () => {
    expect(
      filterArgumentIds(args, {
        ...base,
        numericRanges: { age: [20, 30] },
        enabledRanges: { age: true },
        includeEmptyValues: { age: true },
      }),
    ).toEqual(["A1", "A2", "A3", "A4", "A5"]);
  });

  it("数値範囲 + 空の値を含める + テキスト検索", () => {
    expect(
      filterArgumentIds(args, {
        ...base,
        numericRanges: { age: [20, 30] },
        enabledRanges: { age: true },
        includeEmptyValues: { age: true },
        textSearch: "子育て",
      }),
    ).toEqual(["A1", "A2", "A3", "A4"]);
  });

  describe("数値範囲の境目", () => {
    const ages = ["19", "20", " 25 ", "30", "31", "不明", "  "].map((age) => mk(`age:${age}`, "意見", { age }));
    const range = { ...base, numericRanges: { age: [20, 30] as [number, number] }, enabledRanges: { age: true } };

    it("両端を含み、範囲の外と数値でない値は除く", () => {
      expect(filterArgumentIds(ages, range)).toEqual(["age:20", "age: 25 ", "age:30"]);
    });

    it("空の値を含めても、空白だけの値が加わるだけで、数値でない値は除く", () => {
      expect(filterArgumentIds(ages, { ...range, includeEmptyValues: { age: true } })).toEqual([
        "age:20",
        "age: 25 ",
        "age:30",
        "age:  ",
      ]);
    });

    it("有効にしていない範囲では絞り込まない", () => {
      expect(filterArgumentIds(ages, { ...range, enabledRanges: { age: false }, textSearch: "意見" })).toHaveLength(7);
    });
  });
});

describe("getAttributeDisplayNames", () => {
  const shown = (names: string[], opinion_classification?: unknown) =>
    names.map((name) => getAttributeDisplayNames(names, { opinion_classification } as Config).get(name));
  const label = (id: string, name: unknown) => ({ id, name, includes: "定義" });
  const defaults = ["hate_or_insult", "policy_proposal", "age"];
  const defaultNames = ["侮辱・ヘイト表現", "政策・制度への提案", "age"];

  it("利用者が定義したラベルと、ID で書いた既定ラベルを、名前にする", () => {
    const labels = [label(" safety ", " 安全上の指摘 "), "policy_proposal"];
    expect(shown(["safety", "policy_proposal", "age"], { enabled: true, labels })).toEqual([
      "安全上の指摘",
      "政策・制度への提案",
      "age",
    ]);
  });

  it.each([[undefined], [null], [[]]])("labels が %j なら、既定ラベルの名前を使う", (labels) => {
    expect(shown(defaults, { enabled: true, labels })).toEqual(defaultNames);
  });

  it("既定の ID を定義し直していれば、その名前を使う", () => {
    expect(shown(["policy_proposal"], { enabled: true, labels: [label("policy_proposal", "提案")] })).toEqual(["提案"]);
  });

  it.each([
    ["意見の分類が無効", { enabled: false, labels: [label("policy_proposal", "提案")] }],
    ["意見の分類の設定が無い", undefined],
    ["labels に載っていない ID", { enabled: true, labels: ["question"] }],
    ["壊れた labels", { enabled: true, labels: "policy_proposal" }],
    ["壊れたラベル", { enabled: true, labels: [null, 1, label("policy_proposal", " "), label("hate_or_insult", 3)] }],
  ])("%sなら、属性名のまま出す", (_name, setting) => {
    expect(shown(defaults, setting)).toEqual(defaults);
  });

  it("config の無いレポートでも、属性名のまま出す", () => {
    expect([...getAttributeDisplayNames(["age"], undefined)]).toEqual([["age", "age"]]);
  });

  it("同じ名前のラベルや、同じ名前の入力属性があれば、ID を添えて区別する", () => {
    const labels = [label("a", "課題"), label("b", "課題"), label("c", "地域"), label("d", "提案")];
    expect(shown(["a", "b", "c", "地域", "d"], { enabled: true, labels })).toEqual([
      "課題（a）",
      "課題（b）",
      "地域（c）",
      "地域",
      "提案",
    ]);
  });
});
