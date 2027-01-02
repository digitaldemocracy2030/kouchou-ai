import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { FAQ_ITEM_IDS } from "@/lib/faqAnchors";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Faq } from "./Faq";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

// lucide-react は ESM のみ配布で Jest が変換しないため、全アイコンを空コンポーネントにする
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

const AXES_QUESTION = "全体の図の縦軸と横軸が表してるものは？";
const OPINION_QUESTION = "意見とは？";

const scrollIntoView = jest.fn();

beforeAll(() => {
  // jsdom には scrollIntoView が無い
  Element.prototype.scrollIntoView = scrollIntoView;
});

beforeEach(() => {
  scrollIntoView.mockClear();
  window.history.replaceState(null, "", "/faq/");
});

/** Accordion（zag.js）の状態更新を act の中で流す */
async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

/**
 * 質問を押す。Accordion（zag.js）は、フォーカスを受けた見出しのクリックだけを開閉として扱う。
 * ブラウザはクリックでボタンにフォーカスを移すが、fireEvent.click は移さないので、先にフォーカスする
 */
async function clickQuestion(question: string) {
  const button = trigger(question);
  await act(async () => {
    button.focus();
  });
  fireEvent.click(button);
  await flush();
}

async function renderFaq() {
  const utils = render(
    <Provider>
      <Faq />
    </Provider>,
  );
  await flush();
  return utils;
}

/** 質問の見出し（開閉するボタン）。ボタンの名前は「Q」と質問の文を空白でつないだもの */
function trigger(question: string) {
  return screen.getByRole("button", { name: `Q ${question}` });
}

describe("よくあるご質問の各項目への直接リンク（#1420）", () => {
  it("どの項目にも、ほかと重ならない ID が付く", async () => {
    const { container } = await renderFaq();
    const ids = Object.values(FAQ_ITEM_IDS);
    expect(new Set(ids).size).toBe(ids.length);
    for (const id of ids) {
      expect(container.querySelectorAll(`[id="${id}"]`)).toHaveLength(1);
    }
    // 質問の数と ID の数が合う（ID の付け忘れに気づけるようにする）
    expect(screen.getAllByRole("button")).toHaveLength(ids.length);
  });

  it("# なしで開くと、どの項目も閉じている", async () => {
    await renderFaq();
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "false");
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it("項目の ID を # に付けて開くと、その項目だけが開き、見える位置へ送られる", async () => {
    window.history.replaceState(null, "", `/faq/#${FAQ_ITEM_IDS.scatterAxes}`);
    await renderFaq();
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "true");
    expect(trigger(OPINION_QUESTION)).toHaveAttribute("aria-expanded", "false");
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView.mock.contexts[0]).toBe(document.getElementById(FAQ_ITEM_IDS.scatterAxes));
  });

  it("知らない # では何も開かず、エラーにもならない", async () => {
    window.history.replaceState(null, "", "/faq/#no-such-item");
    await renderFaq();
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "false");
    expect(scrollIntoView).not.toHaveBeenCalled();
  });

  it("URL として読めない # でもエラーにならない", async () => {
    window.history.replaceState(null, "", "/faq/#%E0%A4%A");
    await renderFaq();
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "false");
  });

  it("開いたあとに # だけが変わっても、その項目を開く", async () => {
    await renderFaq();
    window.history.replaceState(null, "", `/faq/#${FAQ_ITEM_IDS.opinion}`);
    await act(async () => {
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    await flush();
    expect(trigger(OPINION_QUESTION)).toHaveAttribute("aria-expanded", "true");
  });

  it("項目を開くと、その項目の URL がアドレスバーに出る（履歴は増やさない）", async () => {
    await renderFaq();
    const before = window.history.length;
    await clickQuestion(AXES_QUESTION);
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "true");
    expect(window.location.hash).toBe(`#${FAQ_ITEM_IDS.scatterAxes}`);
    expect(window.history.length).toBe(before);
  });

  it("URL が指している項目を閉じると、# が外れる", async () => {
    window.history.replaceState(null, "", `/faq/?x=1#${FAQ_ITEM_IDS.scatterAxes}`);
    await renderFaq();
    await clickQuestion(AXES_QUESTION);
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "false");
    expect(window.location.hash).toBe("");
    expect(window.location.pathname + window.location.search).toBe("/faq/?x=1");
  });

  it("ほかの項目を閉じても、URL が指している項目の # は残る", async () => {
    await renderFaq();
    await clickQuestion(OPINION_QUESTION);
    await clickQuestion(AXES_QUESTION);
    expect(window.location.hash).toBe(`#${FAQ_ITEM_IDS.scatterAxes}`);
    await clickQuestion(OPINION_QUESTION);
    expect(trigger(OPINION_QUESTION)).toHaveAttribute("aria-expanded", "false");
    expect(trigger(AXES_QUESTION)).toHaveAttribute("aria-expanded", "true");
    expect(window.location.hash).toBe(`#${FAQ_ITEM_IDS.scatterAxes}`);
  });

  it("見出しの違う項目を続けて開いても、先に開いた項目は開いたまま", async () => {
    await renderFaq();
    await clickQuestion("広聴AIとは？");
    await clickQuestion("プロンプトとは？");
    expect(trigger("広聴AIとは？")).toHaveAttribute("aria-expanded", "true");
    expect(trigger("プロンプトとは？")).toHaveAttribute("aria-expanded", "true");
    expect(window.location.hash).toBe(`#${FAQ_ITEM_IDS.prompt}`);
  });
});
