import { SUPPORTED_LANGUAGES } from "../languages";
import { getMessages, messages } from "../messages";

describe("messages", () => {
  it("全言語で同じキーを持つ", () => {
    const jaKeys = Object.keys(messages.ja).sort();
    for (const lang of SUPPORTED_LANGUAGES) {
      expect(Object.keys(messages[lang]).sort()).toEqual(jaKeys);
      expect(Object.keys(messages[lang].chartModes).sort()).toEqual(Object.keys(messages.ja.chartModes).sort());
      expect(Object.keys(messages[lang].steps).sort()).toEqual(Object.keys(messages.ja.steps).sort());
      expect(messages[lang].readingGuideItems).toHaveLength(messages.ja.readingGuideItems.length);
      expect(messages[lang].scatterHelpItems).toHaveLength(messages.ja.scatterHelpItems.length);
      expect(messages[lang].scatterReadingItems).toHaveLength(messages.ja.scatterReadingItems.length);
    }
  });

  it("散布図の下のリンクは、どの言語でも、読み上げ用の名前が見えている字から始まる (#1420)", () => {
    // 見える字が名前に含まれていないと、声で操作する人が見える字を読み上げても押せない（WCAG 2.5.3）
    for (const lang of SUPPORTED_LANGUAGES) {
      expect(messages[lang].scatterCaptionFaqLink).not.toBe("");
      expect(messages[lang].scatterCaptionFaqLinkLabel.startsWith(messages[lang].scatterCaptionFaqLink)).toBe(true);
    }
  });

  it("件数の表記は言語ごとに変わる", () => {
    expect(getMessages("ja").opinionCount(1234)).toBe("意見 1,234件");
    expect(getMessages("en").opinionCount(1234)).toBe("1,234 opinions");
    expect(getMessages("ko").opinionCount(1234)).toBe("의견 1,234건");
  });

  it("散布図の所属表示は言語ごとの書式で組み立てる", () => {
    expect(getMessages("ja").parentCluster("交通")).toBe("所属: 交通");
    expect(getMessages("en").parentCluster("Transport")).toBe("Top-level cluster: Transport");
    expect(getMessages("ko").parentCluster("교통")).toBe("소속: 교통");
  });

  it("読み方の日本語文言は serverless と揃えた原文のまま (#696)", () => {
    expect(messages.ja.readingGuideLead).toBe(
      "このレポートは、集めた意見から論点や課題を見つけるためのものです。表示される件数は、社会全体の支持率を示すものではありません。",
    );
  });
});
