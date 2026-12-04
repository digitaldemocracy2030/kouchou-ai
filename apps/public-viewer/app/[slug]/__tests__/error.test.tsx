import "@testing-library/jest-dom";
import { Provider } from "@/components/ui/provider";
import { fireEvent, render, screen } from "@testing-library/react";
import ErrorPage from "../error";

function renderError(error: Error & { digest?: string }, reset = jest.fn()) {
  render(
    <Provider>
      <ErrorPage error={error} reset={reset} />
    </Provider>,
  );
  return reset;
}

beforeEach(() => {
  jest.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe("レポート画面のエラー表示", () => {
  it("ブラウザでの描画中のエラー（digest なし）では、接続の案内を出さずに表示のエラーとして伝える（#1276）", () => {
    renderError(new TypeError("Cannot read properties of undefined (reading 'toLocaleString')"));

    expect(screen.getByRole("heading", { name: "レポートを表示できませんでした" })).toBeInTheDocument();
    expect(screen.getByText("Cannot read properties of undefined (reading 'toLocaleString')")).toBeInTheDocument();
    expect(screen.queryByText("API接続エラー")).not.toBeInTheDocument();
    expect(screen.queryByText("考えられる原因と対処法")).not.toBeInTheDocument();
  });

  it("サーバーでの取得の失敗（digest あり）では、API 接続エラーとサーバー側からの取得であることを示す", () => {
    renderError(Object.assign(new Error("fetch failed"), { digest: "3453656071" }));

    expect(screen.getByRole("heading", { name: "API接続エラー" })).toBeInTheDocument();
    expect(screen.getByText("サーバーサイド (SSR)")).toBeInTheDocument();
    expect(screen.queryByText("レポートを表示できませんでした")).not.toBeInTheDocument();
  });

  it.each([
    ["描画中のエラー", new Error("render")],
    ["取得の失敗", Object.assign(new Error("fetch failed"), { digest: "1" })],
  ])("%sでもリトライできる", (_label, error) => {
    const reset = renderError(error);
    fireEvent.click(screen.getByRole("button", { name: "リトライする" }));
    expect(reset).toHaveBeenCalledTimes(1);
  });
});
