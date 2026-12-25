import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { AttributeFilterDialog } from "./AttributeFilterDialog";
import type { AttributeMeta, NumericRangeFilters } from "./attributeFilterUtils";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));

beforeAll(() => {
  // Chakra の Dialog（zag.js）は ResizeObserver を要求する（jsdom には無い）
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, "ResizeObserver", { writable: true, value: ResizeObserverStub });
});

const ageMeta: AttributeMeta = {
  name: "age",
  type: "numeric",
  values: ["19", "45", "77"],
  valueCounts: { "19": 1, "45": 1, "77": 1 },
  numericRange: [19, 77],
};

async function renderDialog(initialNumericRanges: NumericRangeFilters = {}) {
  const onApplyFilters = jest.fn();
  render(
    <Provider>
      <AttributeFilterDialog
        attributes={[ageMeta]}
        initialNumericRanges={initialNumericRanges}
        initialEnabledRanges={{ age: true }}
        onApplyFilters={onApplyFilters}
        onClose={() => {}}
      />
    </Provider>,
  );
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
  const [minInput, maxInput] = screen.getAllByRole("spinbutton") as HTMLInputElement[];
  return { onApplyFilters, minInput, maxInput };
}

function apply() {
  fireEvent.click(screen.getByRole("button", { name: "設定を適用" }));
}

// 欄を全選択してキーボードで 1 文字ずつ打つ操作を再現する。
// 1 文字目は全体を置き換え、2 文字目以降はその時点で欄に表示されている値の末尾に足す
// （jsdom の fireEvent.change は caret を扱えないため、表示値に追記して近似する）。
function typeInto(input: HTMLInputElement, text: string) {
  fireEvent.change(input, { target: { value: text[0] } });
  for (const ch of text.slice(1)) {
    fireEvent.change(input, { target: { value: input.value + ch } });
  }
}

describe("AttributeFilterDialog の数値範囲入力", () => {
  it("入力途中の値を丸めず、そのまま欄に残す", async () => {
    const { minInput, maxInput } = await renderDialog();
    fireEvent.change(maxInput, { target: { value: "5" } }); // 最小値 19 より小さい途中の値
    expect(maxInput.value).toBe("5");
    fireEvent.change(minInput, { target: { value: "" } }); // 空欄も途中状態として許す
    expect(minInput.value).toBe("");
  });

  it("30〜50 を 1 文字ずつ入力すると [30, 50] で適用される", async () => {
    const { minInput, maxInput, onApplyFilters } = await renderDialog();
    typeInto(minInput, "30");
    typeInto(maxInput, "50");
    expect(minInput.value).toBe("30");
    expect(maxInput.value).toBe("50");
    apply();
    expect(onApplyFilters).toHaveBeenCalledTimes(1);
    expect(onApplyFilters.mock.calls[0][1]).toEqual({ age: [30, 50] });
  });

  it("最大値 77 を Backspace で 7 にしてから 70 に直せる", async () => {
    const { maxInput, onApplyFilters } = await renderDialog();
    fireEvent.change(maxInput, { target: { value: maxInput.value.slice(0, -1) } }); // End → Backspace
    fireEvent.change(maxInput, { target: { value: `${maxInput.value}0` } });
    expect(maxInput.value).toBe("70");
    apply();
    expect(onApplyFilters.mock.calls[0][1]).toEqual({ age: [19, 70] });
  });

  it("空欄のまま適用した端は、属性の最小・最大値として扱う（0 にしない）", async () => {
    const { minInput, maxInput, onApplyFilters } = await renderDialog();
    fireEvent.change(minInput, { target: { value: "" } });
    fireEvent.change(maxInput, { target: { value: "" } });
    apply();
    expect(onApplyFilters.mock.calls[0][1]).toEqual({ age: [19, 77] });
  });

  it("最小値が最大値より大きいまま適用したら、両端を入れ替える", async () => {
    const { minInput, maxInput, onApplyFilters } = await renderDialog();
    typeInto(minInput, "60");
    typeInto(maxInput, "30");
    apply();
    expect(onApplyFilters.mock.calls[0][1]).toEqual({ age: [30, 60] });
  });

  it("適用済みの範囲を開き直すと欄に表示される", async () => {
    const { minInput, maxInput } = await renderDialog({ age: [25, 40] });
    expect(minInput.value).toBe("25");
    expect(maxInput.value).toBe("40");
  });
});

describe("AttributeFilterDialog の属性 0 件の案内", () => {
  afterEach(() => {
    window.history.replaceState(null, "", "/");
  });

  it.each([
    ["en", "This report has no attributes available for filtering."],
    ["ko", "이 보고서에는 필터링에 사용할 수 있는 속성 정보가 없습니다."],
  ])("%s でも閲覧者向けの文言を出す（作成者向けの CSV の案内は出さない）", async (lang, expected) => {
    window.history.replaceState(null, "", `/report?lang=${lang}`);
    render(
      <Provider>
        <LanguageProvider>
          <AttributeFilterDialog attributes={[]} onApplyFilters={() => {}} onClose={() => {}} />
        </LanguageProvider>
      </Provider>,
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(screen.getByText(expected)).toBeInTheDocument();
    expect(screen.queryByText(/CSV/)).not.toBeInTheDocument();
  });
});

describe("AttributeFilterDialog の属性の選択", () => {
  const genderMeta: AttributeMeta = {
    name: "性別",
    type: "categorical",
    values: ["女性", "男性"],
    valueCounts: { 女性: 12, 男性: 34 },
  };

  type Props = Partial<ComponentProps<typeof AttributeFilterDialog>>;
  async function open(props: Props = {}) {
    const onApplyFilters = jest.fn();
    const onClose = jest.fn();
    render(
      <Provider>
        <AttributeFilterDialog
          attributes={[genderMeta, ageMeta]}
          {...props}
          onApplyFilters={onApplyFilters}
          onClose={onClose}
        />
      </Provider>,
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    /** 適用して、親に渡された条件を返す */
    const applied = () => {
      fireEvent.click(screen.getByText("設定を適用"));
      const [filters, ranges, includeEmpty, enabled, text] = onApplyFilters.mock.calls.at(-1) ?? [];
      return { filters, ranges, includeEmpty, enabled, text };
    };
    return { applied, onClose };
  }
  const box = (name: string) => screen.getByLabelText(name) as HTMLInputElement;
  // 枠・件数もクリックの対象なので、チェックボックス本体は input を直接操作する（キーボードの Space と同じ経路）
  const toggle = async (name: string) => {
    fireEvent.click(box(name));
    await act(async () => {});
  };

  it("選んだ値を属性ごとに渡し、全部外した属性は条件から消す", async () => {
    const { applied, onClose } = await open();
    await toggle("女性");
    expect(applied().filters).toEqual({ 性別: ["女性"] });
    expect(onClose).toHaveBeenCalled();
    await toggle("男性");
    expect(applied().filters).toEqual({ 性別: ["女性", "男性"] });
    await toggle("女性");
    expect(applied().filters).toEqual({ 性別: ["男性"] });
    await toggle("男性");
    // 空の配列を残すと、条件が無いのに「絞り込み中」と数えられる
    expect(applied().filters).toEqual({});
  });

  it("値ごとの件数を出し、件数の部分を押しても選べる", async () => {
    const { applied } = await open();
    expect(screen.getByText("34")).toBeInTheDocument();
    fireEvent.click(screen.getByText("12"));
    expect(applied().filters).toEqual({ 性別: ["女性"] });
  });

  it("値の文字を続けて押すと、1 回ごとに選択と解除が切り替わる", async () => {
    const { applied } = await open();
    for (const expected of [{ 性別: ["女性"] }, {}, { 性別: ["女性"] }, {}]) {
      fireEvent.click(screen.getByText("女性"));
      await act(async () => {});
      expect(applied().filters).toEqual(expected);
    }
  });

  it("適用中の条件を開き直すと、選んだ値だけにチェックが付いている", async () => {
    await open({
      initialFilters: { 性別: ["男性"] },
      initialEnabledRanges: { age: true },
      initialIncludeEmptyValues: { age: true },
    });
    expect(box("男性").checked).toBe(true);
    expect(box("女性").checked).toBe(false);
    expect(box("フィルター有効化").checked).toBe(true);
    expect(box("空の値を含める").checked).toBe(true);
  });

  it("数値の範囲と「空の値を含める」は、有効にするまで操作できない", async () => {
    const { applied } = await open();
    const controls = () => [box("空の値を含める"), ...(screen.getAllByRole("spinbutton") as HTMLInputElement[])];
    expect(controls().map((control) => control.disabled)).toEqual([true, true, true]);

    await toggle("フィルター有効化");
    expect(controls().map((control) => control.disabled)).toEqual([false, false, false]);
    await toggle("空の値を含める");
    expect(applied()).toMatchObject({ enabled: { age: true }, includeEmpty: { age: true } });
  });

  it("「すべてクリア」は、値・範囲・空の値・テキスト検索をすべて外す", async () => {
    const { applied } = await open({
      initialFilters: { 性別: ["男性"] },
      initialNumericRanges: { age: [30, 40] },
      initialEnabledRanges: { age: true },
      initialIncludeEmptyValues: { age: true },
      initialTextSearch: "公園",
    });
    expect(applied()).toMatchObject({ filters: { 性別: ["男性"] }, ranges: { age: [30, 40] }, text: "公園" });
    fireEvent.click(screen.getByText("すべてクリア"));
    await act(async () => {});
    expect(applied()).toEqual({ filters: {}, ranges: { age: [19, 77] }, includeEmpty: {}, enabled: {}, text: "" });
  });

  it("値が 100 を超える属性でも、同じように選べて件数が出る", async () => {
    const values = Array.from({ length: 101 }, (_, index) => `市${index}`);
    const valueCounts = Object.fromEntries(values.map((value, index) => [value, 1000 + index]));
    const { applied } = await open({
      attributes: [{ name: "市区町村", type: "categorical", values, valueCounts }],
      initialFilters: { 市区町村: ["市1"] },
    });
    expect(box("市1").checked).toBe(true);
    expect(box("市2").checked).toBe(false);
    expect(screen.getByText("1002")).toBeInTheDocument();
    await toggle("市2");
    expect(applied().filters).toEqual({ 市区町村: ["市1", "市2"] });
  });
});
