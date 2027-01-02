import { findSearchRanges, splitBySearch } from "./searchHighlight";

describe("findSearchRanges", () => {
  it("一致した範囲を、前から順に返す", () => {
    expect(findSearchRanges("バスが来ない。バス停も遠い。", "バス")).toEqual([
      [0, 2],
      [7, 9],
    ]);
  });

  it("検索語が空、または空白だけなら、何も返さない", () => {
    expect(findSearchRanges("意見", "")).toEqual([]);
    expect(findSearchRanges("意見", "   ")).toEqual([]);
  });

  it("一致が無ければ、何も返さない", () => {
    expect(findSearchRanges("意見", "バス")).toEqual([]);
    expect(findSearchRanges("", "バス")).toEqual([]);
  });

  it("大文字と小文字を区別せず、検索語の前後の空白を除く", () => {
    expect(findSearchRanges("Wi-Fi と wi-fi", " WI-FI ")).toEqual([
      [0, 5],
      [8, 13],
    ]);
  });

  it("検索語の中の空白は、そのまま探す", () => {
    expect(findSearchRanges("AI の 活用", "の 活")).toEqual([[3, 6]]);
    expect(findSearchRanges("AIの活用", "の 活")).toEqual([]);
  });

  it("重なる一致は、前から順に重ならないように取る", () => {
    expect(findSearchRanges("ああああ", "ああ")).toEqual([
      [0, 2],
      [2, 4],
    ]);
    expect(findSearchRanges("あああ", "ああ")).toEqual([[0, 2]]);
  });

  it("正規表現の記号を、ただの字として探す", () => {
    expect(findSearchRanges("費用は(概算).*円", "(概算).*")).toEqual([[3, 9]]);
  });

  it("絞り込み（小文字にして includes）が一致とする文では、必ず 1 つ以上の範囲を返す", () => {
    const cases: Array<[string, string]> = [
      ["エレベーターが遅い", "エレベーター"],
      ["ABC abc AbC", "abc"],
      ["改行\nを含む文", "を含む"],
      ["絵文字👍もある", "👍"],
      ["ＡＢＣ全角", "ａｂｃ"],
    ];
    for (const [text, query] of cases) {
      expect(text.toLowerCase().includes(query.trim().toLowerCase())).toBe(true);
      expect(findSearchRanges(text, query).length).toBeGreaterThan(0);
    }
  });

  it("小文字にすると長さが変わる字を含む文では、ずれた位置に印を付けないよう、何も返さない", () => {
    // "İ"（U+0130）は小文字にすると 2 文字になる
    expect("İ".toLowerCase()).toHaveLength(2);
    expect(findSearchRanges("İstanbul のバス", "バス")).toEqual([]);
  });
});

describe("splitBySearch", () => {
  it("一致した部分とそれ以外に、順番を保って分ける。つなげると元の文に戻る", () => {
    const text = "駅のバス停からバスに乗る";
    const parts = splitBySearch(text, "バス");
    expect(parts).toEqual([
      { text: "駅の", start: 0, match: false },
      { text: "バス", start: 2, match: true },
      { text: "停から", start: 4, match: false },
      { text: "バス", start: 7, match: true },
      { text: "に乗る", start: 9, match: false },
    ]);
    expect(parts.map((part) => part.text).join("")).toBe(text);
  });

  it("文の先頭と末尾の一致では、空の部分を作らない", () => {
    expect(splitBySearch("バスとバス", "バス")).toEqual([
      { text: "バス", start: 0, match: true },
      { text: "と", start: 2, match: false },
      { text: "バス", start: 3, match: true },
    ]);
  });

  it("一致が無いとき、検索語が空のときは、文の全体を 1 つで返す", () => {
    expect(splitBySearch("意見", "バス")).toEqual([{ text: "意見", start: 0, match: false }]);
    expect(splitBySearch("意見", "")).toEqual([{ text: "意見", start: 0, match: false }]);
  });

  it("表示に使うのは元の文の字（大文字・小文字はそのまま）", () => {
    expect(
      splitBySearch("Wi-Fi", "wi-fi")
        .filter((part) => part.match)
        .map((part) => part.text),
    ).toEqual(["Wi-Fi"]);
  });
});
