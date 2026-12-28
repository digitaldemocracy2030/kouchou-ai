import { system } from "@/components/theme/system";
import { ChakraProvider } from "@chakra-ui/react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { ClusterSettingsSection } from "../components/ClusterSettingsSection";
import { useClusterSettings } from "./useClusterSettings";

jest.mock("lucide-react", () => ({ ChevronRightIcon: () => null }));

let latest: ReturnType<typeof useClusterSettings>;
/** 作成画面と同じ配線で、設定欄とフックをつなぐ */
function Harness() {
  latest = useClusterSettings();
  return (
    <ClusterSettingsSection
      clusterLv1={latest.clusterLv1}
      clusterLv2={latest.clusterLv2}
      recommendedClusters={latest.recommendedClusters}
      autoAdjusted={latest.autoAdjusted}
      onLv1Change={latest.handleLv1Change}
      onLv2Change={latest.handleLv2Change}
    />
  );
}

/** 意見 count 件を読み込んだ状態にする */
const open = (count: number) => {
  render(
    <ChakraProvider value={system}>
      <Harness />
    </ChakraProvider>,
  );
  act(() => {
    latest.setRecommended(count);
  });
};
const inputs = () => screen.getAllByRole("spinbutton");
const press = (name: "-" | "+", level: 1 | 2) => fireEvent.click(screen.getAllByRole("button", { name })[level - 1]);
/** 欄に入力して、欄から離れる */
const enter = (level: 1 | 2, value: string) => {
  fireEvent.change(inputs()[level - 1], { target: { value } });
  fireEvent.blur(inputs()[level - 1]);
};
/** 送られる数と、欄に見えている数が同じことを確かめる */
const expectClusters = (lv1: number, lv2: number) => {
  expect([latest.clusterLv1, latest.clusterLv2]).toEqual([lv1, lv2]);
  expect(inputs()[0]).toHaveValue(lv1);
  expect(inputs()[1]).toHaveValue(lv2);
};
const adjusted = () => screen.queryByText(/自動調整されました/);

it.each([
  [1, 2, 4],
  [27, 3, 9],
  [125, 5, 25],
  [1000, 10, 100],
  [100000, 10, 100],
])("意見 %i 件なら、第1階層 %i・第2階層 %i を初期値にする", (count, lv1, lv2) => {
  open(count);
  expectClusters(lv1, lv2);
});

it("ボタンでは押した階層だけが 1 ずつ変わる", () => {
  open(125);
  press("+", 1);
  expectClusters(6, 25);
  press("-", 1);
  expectClusters(5, 25);
  press("+", 2);
  expectClusters(5, 26);
  press("-", 2);
  expectClusters(5, 25);
  expect(adjusted()).not.toBeInTheDocument();
});

it("第2階層は第1階層の2倍を下回らないように直し、直したことを知らせる", () => {
  open(125);
  enter(1, "20");
  expectClusters(20, 40);
  expect(adjusted()).toBeInTheDocument();
  enter(2, "50");
  expectClusters(20, 50);
  expect(adjusted()).not.toBeInTheDocument();
  enter(2, "39");
  expectClusters(20, 40);
  expect(adjusted()).toBeInTheDocument();
});

it("上限と下限を超えた入力は、範囲内に収める", () => {
  open(125);
  enter(1, "0");
  expectClusters(2, 25);
  enter(2, "0");
  expectClusters(2, 4);
  enter(1, "41");
  expectClusters(40, 80);
  enter(2, "1001");
  expectClusters(40, 1000);
});

it.each([
  ["下限のまま第1階層に下限未満", 1, 1, "1", [2, 4]],
  ["上限のまま第1階層に上限超え", 100000, 1, "41", [40, 100]],
  ["2倍ちょうどのまま第2階層に2倍未満", 1, 2, "3", [2, 4]],
] as const)("直した結果が元の数と同じでも、欄を送る数に合わせる（%s）", (_, count, level, value, [lv1, lv2]) => {
  open(count);
  if (lv1 === 40) enter(1, "40");
  enter(level, value);
  expectClusters(lv1, lv2);
});

it("小数は整数に丸めて、見えている数をそのまま送る", () => {
  open(125);
  enter(1, "5.4");
  expectClusters(5, 25);
  enter(1, "5.5");
  expectClusters(6, 25);
  enter(2, "30.7");
  expectClusters(6, 31);
  enter(2, "31.2");
  expectClusters(6, 31);
});

it("リセットすると、前の入力から決めた数を残さず、欄も隠す", () => {
  open(1000);
  enter(1, "40");
  enter(2, "10");
  act(() => latest.resetClusterSettings());
  expect([latest.clusterLv1, latest.clusterLv2, latest.recommendedClusters]).toEqual([5, 50, null]);
  expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
  act(() => {
    latest.setRecommended(27);
  });
  expect(adjusted()).not.toBeInTheDocument();
});
