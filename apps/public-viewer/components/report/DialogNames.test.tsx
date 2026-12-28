import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { LanguageProvider } from "@/lib/i18n/LanguageContext";
import { act, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { AttributeFilterDialog } from "./AttributeFilterDialog";
import { DisplaySettingDialog } from "./DisplaySettingDialog";

// jsdom には structuredClone が無く、Chakra v3 の recipe 処理が必要とするため補う
globalThis.structuredClone ??= <T,>(value: T): T => (value === undefined ? value : JSON.parse(JSON.stringify(value)));

beforeAll(() => {
  // Chakra の Dialog（zag.js）は ResizeObserver を要求する（jsdom には無い）
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, "ResizeObserver", { writable: true, value: ResizeObserverStub });
});

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

async function renderIn(language: string, dialog: ReactNode) {
  window.history.replaceState(null, "", `/?lang=${language}`);
  render(
    <Provider>
      <LanguageProvider>{dialog}</LanguageProvider>
    </Provider>,
  );
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

it.each([
  ["ja", "表示設定", "意見グループの境界線を表示"],
  ["en", "Display settings", "Show group boundaries"],
])("表示設定のダイアログと境界線のスイッチに読み上げ用の名前がある（%s）", async (language, name, switchName) => {
  await renderIn(
    language,
    <DisplaySettingDialog onClose={() => {}} onChangeFilter={() => {}} currentMaxDensity={0.2} currentMinValue={5} />,
  );
  expect(screen.getByRole("dialog", { name })).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: switchName })).toBeChecked();
});

it.each([
  ["ja", "フィルタ"],
  ["en", "Filter"],
])("フィルタのダイアログに読み上げ用の名前がある（%s）", async (language, name) => {
  await renderIn(language, <AttributeFilterDialog attributes={[]} onClose={() => {}} onApplyFilters={() => {}} />);
  expect(screen.getByRole("dialog", { name })).toBeInTheDocument();
});
