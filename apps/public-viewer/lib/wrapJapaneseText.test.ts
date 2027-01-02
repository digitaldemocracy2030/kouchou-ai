import { wrapJapaneseText } from "./wrapJapaneseText";

it("行頭の句読点と閉じ括弧を避ける", () => {
  expect(wrapJapaneseText("あいう、え", 3)).toBe("あい<br />う、え");
  expect(wrapJapaneseText("あいう）え", 3)).toBe("あい<br />う）え");
});
it("開き括弧を行末に残さない", () => {
  expect(wrapJapaneseText("あい「うえ", 3)).toBe("あい<br />「うえ");
});
it("結合文字・絵文字を分割せず既存改行を保持する", () => {
  expect(wrapJapaneseText("か\u3099👨‍👩‍👧‍👦あ\nい", 1)).toBe("か\u3099<br />👨‍👩‍👧‍👦<br />あ<br />い");
});
it("狭い幅と連続約物でも停止して文字を失わない", () => {
  expect(wrapJapaneseText("（（あ））。", 1).replaceAll("<br />", "")).toBe("（（あ））。");
  expect(wrapJapaneseText("abc", 0)).toBe("a<br />b<br />c");
  expect(wrapJapaneseText("", 3)).toBe("");
});
it("入力に含まれるHTMLをテキストとして表示する", () => {
  expect(wrapJapaneseText("<b>&</b>")).toBe("&lt;b&gt;&amp;&lt;/b&gt;");
});

describe("検索語と一致した箇所の強調（#1421）", () => {
  it("一致した箇所を <b> で囲む。強調を渡さなければ、これまでと同じ", () => {
    expect(wrapJapaneseText("バスが来ない", 30, "バス")).toBe("<b>バス</b>が来ない");
    expect(wrapJapaneseText("バスが来ない", 30)).toBe("バスが来ない");
    expect(wrapJapaneseText("バスが来ない", 30, "")).toBe("バスが来ない");
    expect(wrapJapaneseText("バスが来ない", 30, "電車")).toBe("バスが来ない");
  });

  it("大文字と小文字を区別せず、何度出てきても全部を囲む", () => {
    expect(wrapJapaneseText("Wi-Fi と wi-fi", 30, "WI-FI")).toBe("<b>Wi-Fi</b> と <b>wi-fi</b>");
  });

  it("一致が折り返しをまたぐときは、行ごとに閉じる（タグが改行をまたがない）", () => {
    expect(wrapJapaneseText("あいうえお", 3, "うえ")).toBe("あい<b>う</b><br /><b>え</b>お");
  });

  it("元の文の改行の後でも、位置がずれない", () => {
    expect(wrapJapaneseText("バス\n電車とバス", 30, "バス")).toBe("<b>バス</b><br />電車と<b>バス</b>");
  });

  it("文に含まれる HTML の記号は字として表示し、足した <b> だけが書式になる", () => {
    expect(wrapJapaneseText("<b>バス</b> & 電車", 30, "バス")).toBe("&lt;b&gt;<b>バス</b>&lt;/b&gt; &amp; 電車");
    // 検索語そのものに記号があっても、escape してから囲む
    expect(wrapJapaneseText("A<B のとき", 30, "a<b")).toBe("<b>A&lt;B</b> のとき");
  });

  it("強調しても、折り返す位置は変わらない", () => {
    const text = "あいう、えおかきくけこ（さしす）せそ";
    const plain = wrapJapaneseText(text, 5);
    const marked = wrapJapaneseText(text, 5, "えお");
    expect(marked.replaceAll("<b>", "").replaceAll("</b>", "")).toBe(plain);
  });
});
