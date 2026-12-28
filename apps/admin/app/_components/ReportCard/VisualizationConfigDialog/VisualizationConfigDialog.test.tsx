import { system } from "@/components/theme/system";
import { toaster } from "@/components/ui/toaster";
import type { Report, ReportDisplayConfig } from "@/type";
import { ChakraProvider } from "@chakra-ui/react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VisualizationConfigDialog } from "./VisualizationConfigDialog";
import { fetchVisualizationConfig, updateVisualizationConfig } from "./actions";

jest.mock("./actions", () => ({ fetchVisualizationConfig: jest.fn(), updateVisualizationConfig: jest.fn() }));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));
// jsdom には ResizeObserver と scrollTo がなく、選択欄を開くと例外になる
Element.prototype.scrollTo = () => {};
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

const initial: ReportDisplayConfig = {
  version: "1",
  enabledCharts: ["scatterAll", "scatterDensity", "treemap"],
  defaultChart: "treemap",
  chartOrder: ["treemap", "scatterDensity", "scatterAll"],
  params: { showClusterLabels: false, scatterDensity: { maxDensity: 0.4, minValue: 8 } },
};
const setIsOpen = jest.fn();
const mount = () =>
  render(
    <ChakraProvider value={system}>
      <VisualizationConfigDialog
        report={{ slug: "test" } as Report}
        isOpen
        setIsVisualizationConfigDialogOpen={setIsOpen}
      />
    </ChakraProvider>,
  );
beforeEach(() => {
  jest.clearAllMocks();
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: true, config: initial });
  jest.mocked(updateVisualizationConfig).mockResolvedValue({ success: true });
});

test("閾値を保存して開き直せ、他の設定を保持する", async () => {
  const view = mount();
  const percentage = await screen.findByLabelText("表示する密度の上位割合（%）");
  expect(percentage).toHaveValue(40);
  fireEvent.change(percentage, { target: { value: "35" } });
  fireEvent.change(screen.getByLabelText("意見グループの最小サンプル数"), { target: { value: "7" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  const saved = { ...initial, params: { ...initial.params, scatterDensity: { maxDensity: 0.35, minValue: 7 } } };
  await waitFor(() => expect(updateVisualizationConfig).toHaveBeenCalledWith("test", saved));
  view.unmount();
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: true, config: saved });
  mount();
  expect(await screen.findByLabelText("表示する密度の上位割合（%）")).toHaveValue(35);
  expect(screen.getByLabelText("意見グループの最小サンプル数")).toHaveValue(7);
});

test.each(["", "-1", "101"])("割合%sは保存しない", async (value) => {
  mount();
  fireEvent.change(await screen.findByLabelText("表示する密度の上位割合（%）"), { target: { value } });
  expect(screen.getByRole("button", { name: "保存" })).toBeDisabled();
  expect(updateVisualizationConfig).not.toHaveBeenCalled();
});

test.each(["", "-1", "1.5"])("最小件数%sは保存しない", async (value) => {
  mount();
  fireEvent.change(await screen.findByLabelText("意見グループの最小サンプル数"), { target: { value } });
  expect(screen.getByRole("button", { name: "保存" })).toBeDisabled();
});

test("未設定なら20%・5件を表示する", async () => {
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: true, config: null });
  mount();
  expect(await screen.findByLabelText("表示する密度の上位割合（%）")).toHaveValue(20);
  expect(screen.getByLabelText("意見グループの最小サンプル数")).toHaveValue(5);
});

test.each([
  [0.07, 7],
  [0.29, 29],
  [0.123456, 12.3456],
])("保存済み割合%sの表示に丸め誤差や末尾のゼロを付けない", async (maxDensity, percentage) => {
  const config = {
    ...initial,
    params: { ...initial.params, scatterDensity: { ...initial.params?.scatterDensity, maxDensity } },
  };
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: true, config });
  mount();
  expect(await screen.findByLabelText("表示する密度の上位割合（%）")).toHaveDisplayValue(String(percentage));
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => expect(updateVisualizationConfig).toHaveBeenCalledWith("test", config));
});

test("取得失敗時にデフォルト値で既存設定を上書きしない", async () => {
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: false, error: "error" });
  mount();
  // 開いた状態を戻さないと、次に押しても開かない
  await waitFor(() => expect(setIsOpen).toHaveBeenCalledWith(false));
  expect(toaster.create).toHaveBeenCalledWith(expect.objectContaining({ type: "error" }));
  expect(screen.queryByRole("button", { name: "保存" })).not.toBeInTheDocument();
  expect(updateVisualizationConfig).not.toHaveBeenCalled();
});

test("未保存のレポートで密度だけ変えて保存しても、表示の一覧と初期表示の自動選択を変えない", async () => {
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({ success: true, config: null });
  mount();
  fireEvent.change(await screen.findByLabelText("表示する密度の上位割合（%）"), { target: { value: "35" } });
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() =>
    expect(updateVisualizationConfig).toHaveBeenCalledWith("test", {
      version: "1",
      enabledCharts: ["scatterAll", "scatterDetail", "scatterDensity", "treemap", "hierarchyList", "opposition"],
      defaultChart: null,
      params: { scatterDensity: { maxDensity: 0.35, minValue: 5 } },
    }),
  );
});

test("詳細クラスタと対立軸ビューを後から加えられる", async () => {
  mount();
  for (const label of ["散布図（詳細クラスタ）", /^対立軸ビュー/]) {
    const checkbox = await screen.findByRole("checkbox", { name: label });
    fireEvent.click(checkbox);
    await waitFor(() => expect(checkbox).toBeChecked());
  }
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => expect(updateVisualizationConfig).toHaveBeenCalled());
  expect(jest.mocked(updateVisualizationConfig).mock.calls[0][1].enabledCharts).toEqual([
    ...initial.enabledCharts,
    "scatterDetail",
    "opposition",
  ]);
});

/** 保存を押して、送った設定を返す */
async function save() {
  fireEvent.click(screen.getByRole("button", { name: "保存" }));
  await waitFor(() => expect(updateVisualizationConfig).toHaveBeenCalledTimes(1));
  return jest.mocked(updateVisualizationConfig).mock.calls[0][1];
}

test("初期表示のチャートを外すと一覧から消え、初期表示は残るチャートに移る", async () => {
  mount();
  // fireEvent.click では、DOM の印だけが先に変わって設定への反映が後になるため、userEvent で待つ
  await userEvent.setup().click(await screen.findByRole("checkbox", { name: "ツリーマップ" }));
  await waitFor(() => expect(screen.getByRole("checkbox", { name: "ツリーマップ" })).not.toBeChecked());
  expect(await save()).toMatchObject({ enabledCharts: ["scatterAll", "scatterDensity"], defaultChart: "scatterAll" });
});

test("初期表示でないチャートを外しても、初期表示は変えない", async () => {
  mount();
  // fireEvent.click では、DOM の印だけが先に変わって設定への反映が後になるため、userEvent で待つ
  await userEvent.setup().click(await screen.findByRole("checkbox", { name: "散布図（全体）" }));
  await waitFor(() => expect(screen.getByRole("checkbox", { name: "散布図（全体）" })).not.toBeChecked());
  expect(await save()).toMatchObject({ enabledCharts: ["scatterDensity", "treemap"], defaultChart: "treemap" });
});

test("最後の 1 つのチャートは外せないが、他のチャートは加えられる", async () => {
  jest.mocked(fetchVisualizationConfig).mockResolvedValue({
    success: true,
    config: { ...initial, enabledCharts: ["treemap"] },
  });
  mount();
  expect(await screen.findByRole("checkbox", { name: "ツリーマップ" })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "階層リスト" })).toBeEnabled();
});

test("表示中のチャートから初期表示を選んで保存できる", async () => {
  mount();
  const user = userEvent.setup();
  const trigger = await screen.findByRole("combobox", { name: (_, element) => element.tagName === "BUTTON" });
  expect(trigger).toHaveTextContent("ツリーマップ");
  await user.click(trigger);
  const option = await screen.findByRole("option", { name: "散布図（密度）" });
  // 表示しないチャートは初期表示に選べない
  expect(screen.queryByRole("option", { name: "階層リスト" })).not.toBeInTheDocument();
  await user.click(option);
  await waitFor(() => expect(trigger).toHaveTextContent("散布図（密度）"));
  expect(await save()).toEqual({ ...initial, defaultChart: "scatterDensity" });
});

test.each([
  ["0", "0", 0, 0],
  ["100", "1", 1, 1],
])("割合%s%%・最小件数%sは有効な値として保存する", async (percentage, samples, maxDensity, minValue) => {
  mount();
  fireEvent.change(await screen.findByLabelText("表示する密度の上位割合（%）"), { target: { value: percentage } });
  fireEvent.change(screen.getByLabelText("意見グループの最小サンプル数"), { target: { value: samples } });
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect((await save()).params?.scatterDensity).toEqual({ maxDensity, minValue });
});

test("保存に成功したら閉じ、失敗したら理由を知らせて閉じない", async () => {
  jest.mocked(updateVisualizationConfig).mockResolvedValueOnce({ success: false, error: "保存できない理由" });
  mount();
  const button = await screen.findByRole("button", { name: "保存" });
  fireEvent.click(button);
  await waitFor(() =>
    expect(toaster.create).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", description: "保存できない理由" }),
    ),
  );
  expect(setIsOpen).not.toHaveBeenCalled();
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  await waitFor(() => expect(setIsOpen).toHaveBeenCalledWith(false));
});
