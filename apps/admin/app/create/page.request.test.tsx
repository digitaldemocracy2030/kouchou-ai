import { system } from "@/components/theme/system";
import { toaster } from "@/components/ui/toaster";
import { ChakraProvider } from "@chakra-ui/react";
import { configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createReport } from "./api/createReport";
import { useInputData } from "./hooks/useInputData";
import Page from "./page";

// 生成設定の欄は本物を描き、選んだ設定がそのまま送られることと、送れない・失敗した時の扱いを確かめる
jest.mock("./api/createReport", () => ({ createReport: jest.fn() }));
jest.mock("./api/plugins", () => ({ getPlugins: jest.fn(async () => []) }));
jest.mock("./api/promptSources", () => ({
  listPromptSourceReports: jest.fn(async () => ({ success: true, reports: [] })),
}));
jest.mock("./hooks/useInputData");
jest.mock("./components/CsvFileTab", () => ({ CsvFileTab: () => null }));
jest.mock("./components/SpreadsheetTab", () => ({ SpreadsheetTab: () => null }));
jest.mock("./components/PolisFileTab", () => ({ PolisFileTab: () => null }));
jest.mock("./components/ClusterSettingsSection", () => ({ ClusterSettingsSection: () => null }));
jest.mock("./components/EnvironmentCheckDialog/verifyApiKey", () => ({ verifyApiKey: jest.fn() }));
const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({ useRouter: () => ({ replace: mockReplace }) }));
jest.mock("@/components/Header", () => ({ Header: () => null }));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));

// 画面全体を描くので、混んだ環境でも時間切れにならないようにする
jest.setTimeout(15000);
configure({ asyncUtilTimeout: 5000 });

const originalFetch = global.fetch;
const originalResizeObserver = global.ResizeObserver;

const input = {
  inputType: "spreadsheet",
  csv: null,
  csvParsing: false,
  spreadsheetImported: true,
  spreadsheetData: [{ id: "1", comment: "意見" }],
  selectedCommentColumn: "comment",
  csvColumns: ["id", "comment"],
  selectedAttributeColumns: [],
  getInputType: () => "spreadsheet",
};
const mockInput = (override: object = {}) =>
  jest.mocked(useInputData).mockReturnValue({ ...input, ...override } as unknown as ReturnType<typeof useInputData>);

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  mockInput();
  global.ResizeObserver = jest
    .fn()
    .mockImplementation(() => ({ observe: jest.fn(), unobserve: jest.fn(), disconnect: jest.fn() }));
  global.fetch = jest.fn(
    async () =>
      ({
        ok: true,
        json: async () => [
          { value: "chat-a", label: "Chat A", available: true, verified: true },
          { value: "embed-a", label: "Embed A", kind: "embedding", available: true, verified: true },
        ],
      }) as Response,
  );
  jest.mocked(createReport).mockResolvedValue({ success: true });
});
afterEach(() => {
  global.fetch = originalFetch;
  global.ResizeObserver = originalResizeObserver;
});

const button = (name: string) => screen.getByText(name, { selector: "button" });
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
/** チェックを切り替え、画面に反映されるまで待つ */
const toggle = async (label: string) => {
  const checkbox = screen.getByLabelText(label) as HTMLInputElement;
  const before = checkbox.checked;
  fireEvent.click(checkbox);
  await waitFor(() => expect(checkbox.checked).toBe(!before));
};
/** モデル一覧の取得が終わり、モデルが選ばれるまで待つ（未選択でも select の表示は先頭の項目になる） */
const waitForModel = (model: string) =>
  waitFor(() => expect(window.localStorage.getItem("kouchou_ai_model")).toBe(JSON.stringify(model)));
const openPage = async () => {
  render(
    <ChakraProvider value={system}>
      <Page />
    </ChakraProvider>,
  );
  fireEvent.click(button("レポート生成設定"));
  await waitForModel("chat-a");
};
const startCreate = async () => {
  fireEvent.click(button("作成前の確認へ"));
  fireEvent.click(await screen.findByText("未確認のまま作成を開始", { selector: "button" }));
  await waitFor(() => expect(createReport).toHaveBeenCalled());
};
const create = async () => {
  await startCreate();
  return jest.mocked(createReport).mock.calls[0][0];
};
const errorToasts = () =>
  jest
    .mocked(toaster.create)
    .mock.calls.map(([options]) => options)
    .filter((options) => options?.type === "error");

it("既定の設定では、公開範囲を広げず、使わない設定を付けずに送り、成功したら一覧へ移る", async () => {
  await openPage();
  change("ID", "my-report");
  change("調査概要（省略可）", "  概要  ");
  const request = await create();
  expect(request).toMatchObject({
    input: "my-report",
    intro: "概要",
    provider: "openai",
    model: "chat-a",
    embedding_model: "embed-a",
    workers: 30,
    analysis_mode: "hierarchical",
    is_pubcom: true,
    is_embedded_at_local: false,
    enable_source_link: false,
    enable_original_comments: false,
  });
  // タイトルを省略したら、作成日時をタイトルにする
  expect(request.question).toMatch(/^\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}:\d{2}$/);
  expect(request.llm_grouping).toBeUndefined();
  expect(request.local_llm_address).toBeUndefined();
  expect(request.userApiKey).toBeUndefined();
  await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/"));
  expect(errorToasts()).toEqual([]);
});

it("画面で変えた設定を、そのまま送る", async () => {
  await openPage();
  change("APIキー", " sk-user ");
  change("並列実行数", "12");
  for (const label of [
    "csv出力モード",
    "ソースリンク機能を有効にする",
    "元コメントの本文を公開レポートに含める",
    "埋め込み処理をサーバ内で行う",
  ]) {
    await toggle(label);
  }
  change("抽出プロンプト", "抽出の指示");
  change("初期ラベリングプロンプト", "初期の指示");
  change("統合ラベリングプロンプト", "統合の指示");
  change("要約プロンプト", "要約の指示");
  const request = await create();
  expect(request).toMatchObject({
    userApiKey: "sk-user",
    workers: 12,
    is_pubcom: false,
    enable_source_link: true,
    enable_original_comments: true,
    is_embedded_at_local: true,
    prompt: {
      extraction: "抽出の指示",
      initialLabelling: "初期の指示",
      mergeLabelling: "統合の指示",
      overview: "要約の指示",
    },
  });
  // サーバ内埋め込みでは、画面に残っている埋め込みモデルの選択を送らない
  expect(request.embedding_model).toBeUndefined();
});

it("LocalLLM では接続先を送り、サーバ内埋め込みを必ず使う", async () => {
  await openPage();
  change("AIプロバイダー", "local");
  expect(screen.queryByLabelText("APIキー")).not.toBeInTheDocument();
  fireEvent.change(screen.getByPlaceholderText("ollama:11434"), { target: { value: "llm:1234" } });
  expect(screen.getByLabelText("埋め込み処理をサーバ内で行う")).toBeDisabled();
  await waitForModel("chat-a");
  const request = await create();
  expect(request).toMatchObject({ provider: "local", local_llm_address: "llm:1234", is_embedded_at_local: true });
  expect(request.embedding_model).toBeUndefined();
});

it("LLM 直接グルーピングでは指定した件数を送り、無効な件数では進めない", async () => {
  await openPage();
  change("分析方式", "llm_grouping");
  change("分類枠を作るサンプル数", "0");
  expect(button("作成前の確認へ")).toBeDisabled();
  change("分類枠を作るサンプル数", "1");
  change("割り当て1回あたりの件数", "1.5");
  expect(button("作成前の確認へ")).toBeDisabled();
  change("割り当て1回あたりの件数", "15");
  const request = await create();
  expect(request.analysis_mode).toBe("llm_grouping");
  expect(request.llm_grouping).toEqual({
    discovery_sample_size: 1,
    assignment_batch_size: 15,
    use_all_arguments: false,
  });
});

it("CSV の読み込みが終わるまでは、確認へ進めない", async () => {
  mockInput({ inputType: "file", csv: new File(["comment\n意見"], "a.csv"), csvParsing: true });
  await openPage();
  fireEvent.click(button("作成前の確認へ"));
  await waitFor(() => expect(toaster.create).toHaveBeenCalledWith(expect.objectContaining({ type: "warning" })));
  expect(screen.queryByText("未確認のまま作成を開始")).not.toBeInTheDocument();
  await waitFor(() => expect(button("作成前の確認へ")).toBeEnabled());
});

it("使えない ID では、理由を示して確認へ進めず、直せば進める", async () => {
  await openPage();
  change("ID", "Bad ID");
  expect(screen.getByLabelText("ID")).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByText(/英小文字、数字、ハイフンのみ使用できます/)).toBeInTheDocument();
  fireEvent.click(button("作成前の確認へ"));
  await waitFor(() => expect(errorToasts()).toHaveLength(1));
  expect(screen.queryByText("未確認のまま作成を開始")).not.toBeInTheDocument();
  change("ID", "good-id");
  expect(screen.getByLabelText("ID")).toHaveAttribute("aria-invalid", "false");
  expect((await create()).input).toBe("good-id");
});

it.each([
  [
    "api が失敗を返した",
    () => jest.mocked(createReport).mockResolvedValueOnce({ success: false, error: "同じIDのレポートがあります" }),
    "同じIDのレポートがあります",
  ],
  ["送信そのものに失敗した", () => jest.mocked(createReport).mockRejectedValueOnce(new Error("x")), "通信エラー"],
])("%s時は理由を示し、一覧へ移らずに同じ内容で送り直せる", async (_, prepare, message) => {
  prepare();
  await openPage();
  await startCreate();
  await waitFor(() =>
    expect(errorToasts()).toEqual([expect.objectContaining({ description: expect.stringContaining(message) })]),
  );
  expect(mockReplace).not.toHaveBeenCalled();

  const retry = await screen.findByText("未確認のまま作成を開始", { selector: "button" });
  await waitFor(() => expect(retry).toBeEnabled());
  fireEvent.click(retry);
  await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/"));
  const [[first], [second]] = jest.mocked(createReport).mock.calls;
  expect(second).toEqual(first);
});

describe("回答の ID が重複する入力", () => {
  const notice = /番号を自動で振り直しました/;
  const csvInput = (csv: string) => ({
    inputType: "file",
    csv: new File([csv], "a.csv", { type: "text/csv" }),
    getInputType: () => "file",
    selectedAttributeColumns: ["id"],
  });

  it("CSV では番号を振り直して全件を送り、元の id は属性に残し、確認画面で知らせる", async () => {
    mockInput(csvInput("id,comment\n7,意見1\n7,意見2\n8,意見3"));
    await openPage();
    change("ID", "my-report");
    fireEvent.click(button("作成前の確認へ"));
    expect(await screen.findByText(notice)).toBeInTheDocument();
    const { comments } = await create();
    expect(comments).toMatchObject([
      { id: "csv-1", comment: "意見1", attribute_id: "7" },
      { id: "csv-2", comment: "意見2", attribute_id: "7" },
      { id: "csv-3", comment: "意見3", attribute_id: "8" },
    ]);
  });

  it("スプレッドシートでも番号を振り直す", async () => {
    mockInput({
      spreadsheetData: [
        { id: "7", comment: "意見1" },
        { id: "7", comment: "意見2" },
      ],
    });
    await openPage();
    change("ID", "my-report");
    const { comments } = await create();
    expect(comments).toMatchObject([
      { id: "spreadsheet-1", comment: "意見1" },
      { id: "spreadsheet-2", comment: "意見2" },
    ]);
  });

  it("重複がなければ元の id を送り、知らせも出さない", async () => {
    mockInput(csvInput("id,comment\n7,意見1\n8,意見2"));
    await openPage();
    change("ID", "my-report");
    fireEvent.click(button("作成前の確認へ"));
    await screen.findByText("未確認のまま作成を開始", { selector: "button" });
    expect(screen.queryByText(notice)).not.toBeInTheDocument();
    const { comments } = await create();
    expect(comments).toMatchObject([{ id: "7" }, { id: "8" }]);
  });
});
