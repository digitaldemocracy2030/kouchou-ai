import { system } from "@/components/theme/system";
import { toaster } from "@/components/ui/toaster";
import { ChakraProvider } from "@chakra-ui/react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createReport } from "./api/createReport";
import { listPromptSourceReports } from "./api/promptSources";
import { useAISettings } from "./hooks/useAISettings";
import { useInputData } from "./hooks/useInputData";
import { usePluginData } from "./hooks/usePluginData";
import Page from "./page";

jest.mock("./api/createReport", () => ({ createReport: jest.fn() }));
jest.mock("next/navigation", () => ({ useRouter: () => ({ replace: jest.fn() }) }));
jest.mock("@/components/Header", () => ({ Header: () => null }));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));
jest.mock("./hooks/useAISettings");
jest.mock("./hooks/useInputData");
jest.mock("./hooks/usePluginData");
jest.mock("./api/promptSources", () => ({ listPromptSourceReports: jest.fn() }));
// プロンプトの読み込み欄と抽出プロンプト欄だけを本物の Page の状態につないで描く
jest.mock("./components/AISettingsSection", () => ({
  AISettingsSection: ({
    promptLoader,
    promptSettings,
  }: {
    promptLoader?: React.ReactNode;
    promptSettings: { extraction: string; setExtraction: (value: string) => void };
  }) => (
    <>
      {promptLoader}
      <textarea
        aria-label="抽出プロンプト"
        value={promptSettings.extraction}
        onChange={(e) => promptSettings.setExtraction(e.target.value)}
      />
    </>
  ),
}));
jest.mock("./components/CsvFileTab", () => ({ CsvFileTab: () => null }));
jest.mock("./components/SpreadsheetTab", () => ({ SpreadsheetTab: () => null }));
jest.mock("./components/PluginTab", () => ({ PluginTab: () => null }));
jest.mock("./components/ClusterSettingsSection", () => ({ ClusterSettingsSection: () => null }));
jest.mock("./components/EnvironmentCheckDialog/verifyApiKey", () => ({ verifyApiKey: jest.fn() }));
jest.mock("./parseCsv", () => ({ parseCsv: async () => [{ id: "1", answer: "意見", age: "30" }] }));
let mockBodyLimitBytes = Number.POSITIVE_INFINITY;
jest.mock("@/app/utils/requestBodyLimit", () => ({
  ...jest.requireActual("@/app/utils/requestBodyLimit"),
  get SERVER_ACTION_BODY_SIZE_LIMIT_BYTES() {
    return mockBodyLimitBytes;
  },
}));

const originalResizeObserver = global.ResizeObserver;
beforeAll(() => {
  global.ResizeObserver = jest
    .fn()
    .mockImplementation(() => ({ observe: jest.fn(), unobserve: jest.fn(), disconnect: jest.fn() }));
});
afterAll(() => {
  global.ResizeObserver = originalResizeObserver;
});

beforeEach(() => {
  jest.clearAllMocks();
  mockBodyLimitBytes = Number.POSITIVE_INFINITY;
  jest.mocked(useAISettings).mockReturnValue({
    provider: "openai",
    model: "gpt-5.6-luna",
    embeddingModel: "text-embedding-3-small",
    workers: 1,
    analysisMode: "hierarchical",
    userApiKey: "",
    selectedPrices: { chat: null, embedding: null },
    getCurrentModels: () => [],
    getCurrentEmbeddingModels: () => [],
    isEmbeddingModelDisabled: () => false,
  } as unknown as ReturnType<typeof useAISettings>);
  jest.mocked(usePluginData).mockReturnValue({
    plugins: [],
    pluginSelectedCommentColumn: "answer",
    pluginSelectedAttributeColumns: ["age"],
    getPluginState: () => ({ imported: true, data: [{ id: "1", answer: "意見", age: "30" }] }),
  } as unknown as ReturnType<typeof usePluginData>);
  jest.mocked(listPromptSourceReports).mockResolvedValue({
    success: true,
    reports: [{ slug: "group-a", title: "グループA", createdAt: "2026-11-01T00:00:00Z" }],
  });
});

it.each(["file", "spreadsheet", "plugin:source"])(
  "%s経路も確認前に送信せず、戻って修正した内容だけを一度送信する",
  async (inputType) => {
    jest.mocked(useInputData).mockReturnValue({
      inputType,
      csv: new File(["csv"], "test.csv"),
      spreadsheetImported: true,
      spreadsheetData: [{ id: "1", answer: "意見", age: "30" }],
      selectedCommentColumn: "answer",
      csvColumns: ["answer", "age"],
      selectedAttributeColumns: ["age"],
    } as unknown as ReturnType<typeof useInputData>);
    let resolve!: (result: Awaited<ReturnType<typeof createReport>>) => void;
    jest.mocked(createReport).mockReturnValue(
      new Promise((done) => {
        resolve = done;
      }),
    );
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("タイトル（省略可）"), "変更前");
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    expect(await screen.findByRole("dialog")).toBeVisible();
    expect(screen.getByText("コメント列：answer")).toBeVisible();
    expect(createReport).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "設定に戻る" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await user.clear(screen.getByLabelText("タイトル（省略可）"));
    await user.type(screen.getByLabelText("タイトル（省略可）"), "変更後");
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    const start = await screen.findByRole("button", { name: "未確認のまま作成を開始" });
    await user.dblClick(start);
    expect(createReport).toHaveBeenCalledTimes(1);
    expect(createReport).toHaveBeenCalledWith(
      expect.objectContaining({
        inputType,
        question: "変更後",
        comments: [expect.objectContaining({ id: "1", comment: "意見", attribute_age: "30" })],
      }),
    );
    resolve({ success: true });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  },
);

// 本番では、スプレッドシート API とプラグインが属性列を attribute_<列名> の形で返す。
// 選択した列名に attribute_ を重ねて付けると、公開レポートの属性名が「attribute_地域」になる。
it.each([
  ["file", "attribute_地域"],
  ["spreadsheet", "attribute_地域"],
  ["plugin:source", "attribute_地域"],
  ["file", "地域"],
])("%s経路で属性列 %s を選ぶと、attribute_ を二重に付けずに送信する", async (inputType, attrCol) => {
  const row = { id: "1", answer: "意見", [attrCol]: "東京" };
  jest.mocked(useInputData).mockReturnValue({
    inputType,
    csv: new File(["csv"], "test.csv"),
    spreadsheetImported: true,
    spreadsheetData: [row],
    selectedCommentColumn: "answer",
    csvColumns: ["answer", attrCol],
    selectedAttributeColumns: [attrCol],
  } as unknown as ReturnType<typeof useInputData>);
  jest.mocked(usePluginData).mockReturnValue({
    plugins: [],
    pluginSelectedCommentColumn: "answer",
    pluginSelectedAttributeColumns: [attrCol],
    getPluginState: () => ({ imported: true, data: [row] }),
  } as unknown as ReturnType<typeof usePluginData>);
  const parseCsv = jest.requireMock("./parseCsv") as { parseCsv: () => Promise<unknown[]> };
  const originalParseCsv = parseCsv.parseCsv;
  parseCsv.parseCsv = async () => [row];
  jest.mocked(createReport).mockResolvedValue({ success: true } as Awaited<ReturnType<typeof createReport>>);
  try {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    await user.click(await screen.findByRole("button", { name: "未確認のまま作成を開始" }));
    await waitFor(() => expect(createReport).toHaveBeenCalledTimes(1));
    const [{ comments }] = jest.mocked(createReport).mock.calls[0];
    expect(comments).toEqual([{ id: "1", comment: "意見", source: null, url: null, attribute_地域: "東京" }]);
  } finally {
    parseCsv.parseCsv = originalParseCsv;
  }
});

it("送信データが Server Action の本文上限を超えるときは、確認に進まず上限を案内する（s002）", async () => {
  jest.mocked(useInputData).mockReturnValue({
    inputType: "file",
    csv: new File(["csv"], "test.csv"),
    spreadsheetImported: false,
    spreadsheetData: [],
    selectedCommentColumn: "answer",
    csvColumns: ["answer", "age"],
    selectedAttributeColumns: ["age"],
  } as unknown as ReturnType<typeof useInputData>);
  // 本物の上限（100MB）の代わりに、このテストの送信データより小さい上限にする
  mockBodyLimitBytes = 64;
  render(
    <ChakraProvider value={system}>
      <Page />
    </ChakraProvider>,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));

  await waitFor(() =>
    expect(toaster.create).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "error",
        title: "送信データが大きすぎます",
        description: expect.stringContaining("上限（約 100 MB）"),
      }),
    ),
  );
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(createReport).not.toHaveBeenCalled();
});

describe("既存のレポートからプロンプトを読み込んでいる間は、作成前の確認へ進めない（#1203）", () => {
  const loadedPrompt = "議題に関係する発言だけを抽出する";
  const originalFetch = global.fetch;
  let resolveConfig!: () => void;

  beforeEach(() => {
    jest.mocked(useInputData).mockReturnValue({
      inputType: "file",
      csv: new File(["csv"], "test.csv"),
      spreadsheetImported: false,
      spreadsheetData: [],
      selectedCommentColumn: "answer",
      csvColumns: ["answer", "age"],
      selectedAttributeColumns: ["age"],
    } as unknown as ReturnType<typeof useInputData>);
    jest.mocked(createReport).mockResolvedValue({ success: true } as Awaited<ReturnType<typeof createReport>>);
    // 設定の取得は、テストが resolveConfig を呼ぶまで終わらない
    global.fetch = jest.fn(
      () =>
        new Promise((done) => {
          resolveConfig = () =>
            done({ ok: true, json: async () => ({ config: { extraction: { prompt: loadedPrompt } } }) } as Response);
        }),
    );
  });
  afterEach(() => {
    global.fetch = originalFetch;
  });

  const startLoad = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByRole("button", { name: "レポート生成設定" }));
    await screen.findByRole("option", { name: "グループA（group-a）" });
    await user.selectOptions(screen.getByLabelText("プロンプトを読み込むレポート"), "group-a");
    await user.click(screen.getByRole("button", { name: "読み込む" }));
  };

  const createAndGetExtraction = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    await user.click(await screen.findByRole("button", { name: "未確認のまま作成を開始" }));
    await waitFor(() => expect(createReport).toHaveBeenCalledTimes(1));
    return jest.mocked(createReport).mock.calls[0][0].prompt.extraction;
  };

  it("設定の取得中は進めず、取得が終わったら読み込んだプロンプトで作成する", async () => {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await startLoad(user);

    const next = screen.getByRole("button", { name: "作成前の確認へ" });
    expect(next).toBeDisabled();
    await user.click(next);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    resolveConfig();
    await waitFor(() => expect(screen.getByRole("button", { name: "作成前の確認へ" })).toBeEnabled());
    expect(await createAndGetExtraction(user)).toBe(loadedPrompt);
  });

  it("取得に失敗した後は、今のプロンプトのまま進める", async () => {
    global.fetch = jest.fn(async () => ({ ok: false, json: async () => ({ detail: "見つかりません" }) }) as Response);
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await startLoad(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("見つかりません");
    await waitFor(() => expect(screen.getByRole("button", { name: "作成前の確認へ" })).toBeEnabled());
    expect(await createAndGetExtraction(user)).not.toBe(loadedPrompt);
  });

  it("上書きの確認待ちの間も進めず、選んだ方のプロンプトで作成する", async () => {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.clear(screen.getByLabelText("抽出プロンプト"));
    await user.type(screen.getByLabelText("抽出プロンプト"), "手元の抽出");
    await startLoad(user);
    resolveConfig();

    const overwrite = await screen.findByRole("button", { name: "上書きする" });
    expect(screen.getByRole("button", { name: "作成前の確認へ" })).toBeDisabled();
    await user.click(overwrite);
    await waitFor(() => expect(screen.getByRole("button", { name: "作成前の確認へ" })).toBeEnabled());
    expect(await createAndGetExtraction(user)).toBe(loadedPrompt);
  });
});

it("Polisの除外済みコメントを外し、選んだ票数だけを付けて送る", async () => {
  jest.mocked(useInputData).mockImplementation(jest.requireActual("./hooks/useInputData").useInputData);
  jest.mocked(createReport).mockResolvedValue({ success: true });
  const parseCsv = jest.requireMock("./parseCsv") as typeof import("./parseCsv");
  const originalParseCsv = parseCsv.parseCsv;
  parseCsv.parseCsv = jest.requireActual("./parseCsv").parseCsv;
  try {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Polis" }));
    const input = screen.getByLabelText("コメント（comments.csv）");
    await user.upload(input, new File(["id,comment\n1,意見"], "other.csv", { type: "text/csv" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("comments.csv を選んでください");

    const csv =
      "comment-id,author-id,agrees,disagrees,moderated,comment-body\n1,9,3,2,1,分析対象\n2,9,1,0,-1,除外する行";
    await user.upload(input, new File([csv], "comments.csv", { type: "text/csv" }));
    expect(await screen.findByText(/分析対象 1 件／Polisで除外済み 1 件/)).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Polis 賛成票" }));
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    expect(await screen.findByText("入力元：Polis")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "未確認のまま作成を開始" }));
    await waitFor(() => expect(createReport).toHaveBeenCalledTimes(1));
    const [request] = jest.mocked(createReport).mock.calls[0];
    expect(request.inputType).toBe("file");
    expect(request.comments).toEqual([{ id: "1", comment: "分析対象", "attribute_Polis 賛成票": "3" }]);
  } finally {
    parseCsv.parseCsv = originalParseCsv;
  }
});

it("Polisの参加者別投票を後から足すと読み直し、全体の票数だけを属性に選べる", async () => {
  jest.mocked(useInputData).mockImplementation(jest.requireActual("./hooks/useInputData").useInputData);
  jest.mocked(createReport).mockResolvedValue({ success: true });
  const parseCsv = jest.requireMock("./parseCsv") as typeof import("./parseCsv");
  const originalParseCsv = parseCsv.parseCsv;
  parseCsv.parseCsv = jest.requireActual("./parseCsv").parseCsv;
  try {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "Polis" }));
    const csv = "comment-id,agrees,disagrees,moderated,comment-body\n1,3,2,1,分析対象\n2,1,0,-1,除外する行";
    await user.upload(
      screen.getByLabelText("コメント（comments.csv）"),
      new File([csv], "comments.csv", { type: "text/csv" }),
    );
    expect(await screen.findByRole("checkbox", { name: "Polis 賛成票" })).not.toBeChecked();
    await user.upload(
      screen.getByLabelText(/^参加者別投票/),
      new File(["participant,group-id,1,2\n20,0,1,1"], "participants-votes.csv", { type: "text/csv" }),
    );
    await user.click(await screen.findByRole("checkbox", { name: "Polis パス票" }));
    expect(screen.queryByRole("checkbox", { name: /グループ/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    await user.click(await screen.findByRole("button", { name: "未確認のまま作成を開始" }));
    await waitFor(() => expect(createReport).toHaveBeenCalledTimes(1));
    const [request] = jest.mocked(createReport).mock.calls[0];
    expect(request.comments).toEqual([{ id: "1", comment: "分析対象", "attribute_Polis パス票": "0" }]);
  } finally {
    parseCsv.parseCsv = originalParseCsv;
  }
});

it("プラグインの取り込み中にPolisへ移っても、Polisのクラスタ数を上書きしない", async () => {
  jest.mocked(useInputData).mockImplementation(jest.requireActual("./hooks/useInputData").useInputData);
  jest.mocked(usePluginData).mockReturnValue({
    plugins: [{ id: "source", name: "プラグイン" }],
    pluginSelectedCommentColumn: "answer",
    pluginSelectedAttributeColumns: [],
    getPluginState: () => ({ imported: true, commentCount: 1000, data: [{ id: "1", answer: "意見" }] }),
  } as unknown as ReturnType<typeof usePluginData>);
  const parseCsv = jest.requireMock("./parseCsv") as typeof import("./parseCsv");
  const originalParseCsv = parseCsv.parseCsv;
  parseCsv.parseCsv = jest.requireActual("./parseCsv").parseCsv;
  try {
    render(
      <ChakraProvider value={system}>
        <Page />
      </ChakraProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("tab", { name: "プラグイン" }));
    await user.click(screen.getByRole("tab", { name: "Polis" }));
    const csv = "comment-id,agrees,disagrees,moderated,comment-body\n1,3,2,1,分析対象";
    await user.upload(
      screen.getByLabelText("コメント（comments.csv）"),
      new File([csv], "comments.csv", { type: "text/csv" }),
    );
    expect(await screen.findByText(/分析対象 1 件/)).toBeVisible();

    // プラグインの取り込みが、Polis に移った後で終わる
    const onPluginDataLoaded = jest.mocked(usePluginData).mock.calls[0][0];
    act(() => onPluginDataLoaded("source", 1000));
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    expect(await screen.findByText("クラスタ数：第1階層 2 / 第2階層 4")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "設定に戻る" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    await user.click(screen.getByRole("tab", { name: "プラグイン" }));
    await user.click(screen.getByRole("button", { name: "作成前の確認へ" }));
    expect(await screen.findByText("クラスタ数：第1階層 10 / 第2階層 100")).toBeVisible();
  } finally {
    parseCsv.parseCsv = originalParseCsv;
  }
});
