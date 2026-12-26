import { system } from "@/components/theme/system";
import { toaster } from "@/components/ui/toaster";
import type { PluginManifest } from "@/type.d";
import { ChakraProvider } from "@chakra-ui/react";
import { act, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createReport } from "./api/createReport";
import { getPlugins, importPluginData, previewPluginData } from "./api/plugins";
import { deleteSpreadsheetData, getSpreadsheetData, importSpreadsheet } from "./api/spreadsheet";
import Page from "./page";

// 入力の取り込みから送信までを、api の呼び出しだけを偽物にして画面の操作で確かめる
jest.mock("./api/createReport", () => ({ createReport: jest.fn() }));
jest.mock("./api/plugins", () => ({
  getPlugins: jest.fn(),
  importPluginData: jest.fn(),
  previewPluginData: jest.fn(),
}));
jest.mock("./api/spreadsheet", () => ({
  importSpreadsheet: jest.fn(),
  getSpreadsheetData: jest.fn(),
  deleteSpreadsheetData: jest.fn(),
}));
jest.mock("./api/promptSources", () => ({
  listPromptSourceReports: jest.fn(async () => ({ success: true, reports: [] })),
}));
jest.mock("./components/EnvironmentCheckDialog/verifyApiKey", () => ({ verifyApiKey: jest.fn() }));
jest.mock("next/navigation", () => ({ useRouter: () => ({ replace: jest.fn() }) }));
// 入力欄を探す処理が遅くならないよう、ここで使わない設定欄は描かない
jest.mock("./components/AISettingsSection", () => ({ AISettingsSection: () => null }));
jest.mock("lucide-react", () => ({ ChevronRightIcon: () => null, DownloadIcon: () => null }));
jest.mock("@/components/Header", () => ({ Header: () => null }));
jest.mock("@/components/ui/file-upload", () => ({
  FileUploadRoot: ({ onFileChange }: { onFileChange: (event: { acceptedFiles: File[] }) => void }) => (
    <input
      aria-label="CSV"
      type="file"
      onChange={(e) => onFileChange({ acceptedFiles: Array.from(e.target.files ?? []) })}
    />
  ),
  FileUploadDropzone: () => null,
  FileUploadList: () => null,
}));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));

// 画面全体を描くので、混んだ環境でも時間切れにならないようにする
jest.setTimeout(15000);
configure({ asyncUtilTimeout: 5000 });

const originalFetch = global.fetch;
const originalResizeObserver = global.ResizeObserver;

const plugin = (overrides: Partial<PluginManifest>) =>
  ({
    id: "youtube",
    name: "YouTube",
    description: "動画のコメント",
    placeholder: "",
    isAvailable: true,
    missingSettings: [],
    ...overrides,
  }) as PluginManifest;

const pluginRow = (n: number) => ({
  "comment-id": `yt-${n}`,
  "comment-body": `動画への意見 ${n}`,
  source: "YouTube",
  url: `https://example.com/${n}`,
  attribute_言語: "ja",
  likeCount: 5,
});
const sheetRow = (n: number) => ({
  id: `s-${n}`,
  comment: `シートの意見 ${n}`,
  source: "sheet",
  url: null,
  attribute_地域: "東京",
});

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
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
  jest.mocked(getPlugins).mockResolvedValue([plugin({})]);
  jest.mocked(createReport).mockResolvedValue({ success: true });
});
afterEach(() => {
  global.fetch = originalFetch;
  global.ResizeObserver = originalResizeObserver;
});

const renderPage = async () => {
  render(
    <ChakraProvider value={system}>
      <Page />
    </ChakraProvider>,
  );
  await screen.findByText("YouTube", { selector: "[role=tab]" });
  // モデル一覧の取得（初期選択）が終わるまで待つ
  await waitFor(() => expect(window.localStorage.getItem("kouchou_ai_model")).toBe('"chat-a"'));
};

const click = (element: HTMLElement) => fireEvent.click(element);
const type = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } });
const button = (name: string) => screen.getByText(name, { selector: "button" });
/** Tabs はフォーカスでも切り替わるので、クリックだけで確実に移る */
const openTab = async (name: string) => {
  click(screen.getByText(name, { selector: "[role=tab]" }));
  await waitFor(() =>
    expect(screen.getByText(name, { selector: "[role=tab]" })).toHaveAttribute("aria-selected", "true"),
  );
};

/** 開いているタブの中（列の選択欄は CSV とスプレッドシートの両方のタブに描かれる） */
const activePanel = () => within(document.querySelector("[role=tabpanel]:not([hidden])") as HTMLElement);

const create = async () => {
  click(button("作成前の確認へ"));
  click(await screen.findByText("未確認のまま作成を開始", { selector: "button" }));
  await waitFor(() => expect(createReport).toHaveBeenCalledTimes(1));
  return jest.mocked(createReport).mock.calls[0][0];
};

const reportIdInput = () => screen.getByLabelText("ID");
const errorToasts = () =>
  jest
    .mocked(toaster.create)
    .mock.calls.map(([options]) => options)
    .filter((options) => options?.type === "error");

describe("プラグインからの取り込み", () => {
  it("プレビューで選んだ属性を付けて、取り込んだ全件を送る", async () => {
    jest
      .mocked(previewPluginData)
      .mockResolvedValue({ success: true, comments: [pluginRow(1)], totalCount: 27, error: null });
    jest.mocked(importPluginData).mockResolvedValue({
      success: true,
      comments: Array.from({ length: 27 }, (_, i) => pluginRow(i + 1)),
      commentCount: 27,
      error: null,
      filePath: null,
    });
    await renderPage();
    await openTab("YouTube");

    const panel = () => screen.getByLabelText("YouTube URL");
    const importButton = () => button("インポート");
    expect(button("プレビュー")).toBeDisabled();
    type(panel(), "https://example.com/video");
    // レポート ID は取り込んだデータの保存名になるので、決まるまで取り込めない
    type(reportIdInput(), "");
    expect(importButton()).toBeDisabled();
    type(reportIdInput(), "my-report");

    click(button("プレビュー"));
    expect(await screen.findByText("27 件")).toBeVisible();
    expect(previewPluginData).toHaveBeenCalledWith("youtube", "https://example.com/video", 10);
    click(screen.getByLabelText("attribute_言語"));

    // プレビューだけでは作成に進めない
    click(button("作成前の確認へ"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(errorToasts()).toHaveLength(1);

    click(importButton());
    expect(await screen.findByText("インポート完了")).toBeVisible();
    expect(importPluginData).toHaveBeenCalledWith("youtube", "https://example.com/video", "my-report", 1000);

    const request = await create();
    expect(request).toMatchObject({ input: "my-report", inputType: "plugin:youtube", cluster: [3, 9] });
    expect(request.comments).toHaveLength(27);
    expect(request.comments[0]).toEqual({
      id: "yt-1",
      comment: "動画への意見 1",
      source: "YouTube",
      url: "https://example.com/1",
      attribute_言語: "ja",
    });
  });

  it.each([
    [
      "api が失敗を返した",
      () =>
        jest.mocked(importPluginData).mockResolvedValue({
          success: false,
          comments: [],
          commentCount: 0,
          error: "動画が見つかりません",
          filePath: null,
        }),
    ],
    ["通信に失敗した", () => jest.mocked(importPluginData).mockRejectedValue(new Error("動画が見つかりません"))],
  ])("%s時は理由を示し、取り込み済みにせず、もう一度試せる", async (_, prepare) => {
    prepare();
    await renderPage();
    await openTab("YouTube");
    type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
    click(button("インポート"));

    await waitFor(() =>
      expect(errorToasts()).toEqual([expect.objectContaining({ description: "動画が見つかりません" })]),
    );
    expect(screen.queryByText("インポート完了")).not.toBeInTheDocument();
    await waitFor(() => expect(button("インポート")).toBeEnabled());
    expect(screen.getByLabelText("YouTube URL")).toHaveValue("https://example.com/video");
  });

  it.each([
    [
      "api が失敗を返した",
      () =>
        jest
          .mocked(previewPluginData)
          .mockResolvedValue({ success: false, comments: [], totalCount: 0, error: "取得上限です" }),
    ],
    ["通信に失敗した", () => jest.mocked(previewPluginData).mockRejectedValue(new Error("取得上限です"))],
  ])("プレビューで%s時も理由を示し、操作できる状態に戻す", async (_, prepare) => {
    prepare();
    await renderPage();
    await openTab("YouTube");
    type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
    click(button("プレビュー"));

    await waitFor(() => expect(errorToasts()).toEqual([expect.objectContaining({ description: "取得上限です" })]));
    await waitFor(() => expect(button("プレビュー")).toBeEnabled());
    expect(screen.queryByText("コメントカラム選択")).not.toBeInTheDocument();
  });

  it("クリアすると取り込んだデータを捨て、取り込み直すまで作成できない", async () => {
    jest
      .mocked(importPluginData)
      .mockResolvedValue({ success: true, comments: [pluginRow(1)], commentCount: 1, error: null, filePath: null });
    await renderPage();
    await openTab("YouTube");
    type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
    click(button("インポート"));
    click(await screen.findByText("クリア", { selector: "button" }));

    expect(screen.getByLabelText("YouTube URL")).toHaveValue("");
    click(button("作成前の確認へ"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(errorToasts()).toHaveLength(1);
  });

  it("別のプラグインを取り込んだりクリアしたりしても、列の選択を変えない", async () => {
    jest.mocked(getPlugins).mockResolvedValue([plugin({}), plugin({ id: "forum", name: "掲示板" })]);
    const forumRow = {
      "comment-id": "f-1",
      "comment-body": "掲示板の意見",
      attribute_言語: "en",
      attribute_板: "議論",
    };
    jest.mocked(previewPluginData).mockImplementation(async (id) => ({
      success: true,
      comments: [id === "forum" ? forumRow : pluginRow(1)],
      totalCount: 1,
      error: null,
    }));
    jest.mocked(importPluginData).mockImplementation(async (id) => ({
      success: true,
      comments: [id === "forum" ? forumRow : pluginRow(1)],
      commentCount: 1,
      error: null,
      filePath: null,
    }));
    // 開いていないプラグインの欄も隠れて描かれているので、見えている方だけを操作する
    const press = async (name: string) => click(await screen.findByRole("button", { name }));
    const column = (name: string) => screen.findByRole("checkbox", { name });
    await renderPage();
    await openTab("YouTube");
    type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
    await press("プレビュー");
    click(await column("attribute_言語"));
    await press("インポート");
    expect(await screen.findByText("インポート完了")).toBeVisible();

    // 同じ名前の列があっても、YouTube で選んだ列を選んだことにしない
    await openTab("掲示板");
    type(await screen.findByLabelText("掲示板 URL"), "https://example.com/forum");
    await press("プレビュー");
    expect(await column("attribute_言語")).not.toBeChecked();
    click(await column("attribute_板"));
    await press("インポート");
    await press("クリア");

    await openTab("YouTube");
    expect(await screen.findByText("インポート完了")).toBeVisible();
    const { inputType, comments } = await create();
    expect(inputType).toBe("plugin:youtube");
    expect(comments).toEqual([expect.objectContaining({ comment: "動画への意見 1", attribute_言語: "ja" })]);
  });

  it("取り込みの途中で別のプラグインに移ったら、後から届いた件数でグループ数を変えない", async () => {
    jest.mocked(getPlugins).mockResolvedValue([plugin({}), plugin({ id: "forum", name: "掲示板" })]);
    const result = (commentCount: number) => ({
      success: true,
      comments: [pluginRow(1)],
      commentCount,
      error: null,
      filePath: null,
    });
    let finishYouTube = () => {};
    jest.mocked(importPluginData).mockImplementation((id) =>
      id === "forum"
        ? Promise.resolve(result(64))
        : new Promise((resolve) => {
            finishYouTube = () => resolve(result(1000));
          }),
    );
    const press = async (name: string) => click(await screen.findByRole("button", { name }));
    await renderPage();
    await openTab("YouTube");
    type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
    await press("インポート");
    await openTab("掲示板");
    type(await screen.findByLabelText("掲示板 URL"), "https://example.com/forum");
    await press("インポート");
    expect(await screen.findByText("インポート完了")).toBeVisible();
    await act(async () => finishYouTube());

    const { inputType, cluster } = await create();
    expect(inputType).toBe("plugin:forum");
    expect(cluster).toEqual([4, 16]);
  });

  it("設定が足りないプラグインは、不足している設定を示して取り込みの操作を出さない", async () => {
    jest
      .mocked(getPlugins)
      .mockResolvedValue([plugin({ isAvailable: false, missingSettings: ["YOUTUBE_API_KEY が未設定"] })]);
    await renderPage();
    await openTab("YouTube");
    expect(screen.getByText(/YOUTUBE_API_KEY が未設定/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "インポート" })).not.toBeInTheDocument();
  });
});

describe("スプレッドシートからの取り込み", () => {
  const urlInput = () => screen.getByPlaceholderText(/docs\.google\.com/);

  it("レポート ID で取り込み、選んだ属性を付けて送る。クリアすると保存したデータも消す", async () => {
    jest.mocked(importSpreadsheet).mockResolvedValue(undefined);
    jest
      .mocked(getSpreadsheetData)
      .mockResolvedValue({ comments: Array.from({ length: 64 }, (_, i) => sheetRow(i + 1)) });
    jest.mocked(deleteSpreadsheetData).mockResolvedValue(undefined);
    await renderPage();
    type(reportIdInput(), "my-report");
    await openTab("Googleスプレッドシート");
    expect(button("データを取得")).toBeDisabled();
    type(urlInput(), "https://docs.google.com/spreadsheets/d/x");
    click(button("データを取得"));

    expect(await screen.findByText(/データ 64 件を取得しました/)).toBeVisible();
    expect(importSpreadsheet).toHaveBeenCalledWith("https://docs.google.com/spreadsheets/d/x", "my-report");
    expect(getSpreadsheetData).toHaveBeenCalledWith("my-report");
    // 取り込んだ後は URL と取得ボタンを固定し、別の URL のデータと取り違えないようにする
    expect(urlInput()).toBeDisabled();
    expect(button("取得済み")).toBeDisabled();

    click(activePanel().getByLabelText("attribute_地域"));
    const request = await create();
    expect(request).toMatchObject({ inputType: "spreadsheet", cluster: [4, 16] });
    expect(request.comments).toHaveLength(64);
    expect(request.comments[0]).toEqual({
      id: "s-1",
      comment: "シートの意見 1",
      source: "sheet",
      url: null,
      attribute_地域: "東京",
    });

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    click(button("データをクリアして再入力"));
    await waitFor(() => expect(urlInput()).toBeEnabled());
    expect(deleteSpreadsheetData).toHaveBeenCalledWith("my-report");
    expect(urlInput()).toHaveValue("");
    expect(activePanel().queryByLabelText("attribute_地域")).not.toBeInTheDocument();
    click(button("作成前の確認へ"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("取り込みに失敗したら理由を示し、同じ URL でもう一度試せる", async () => {
    jest.mocked(importSpreadsheet).mockRejectedValue(new Error("公開設定を確認してください"));
    await renderPage();
    await openTab("Googleスプレッドシート");
    type(urlInput(), "https://docs.google.com/spreadsheets/d/x");
    click(button("データを取得"));

    await waitFor(() =>
      expect(errorToasts()).toEqual([expect.objectContaining({ description: "公開設定を確認してください" })]),
    );
    expect(getSpreadsheetData).not.toHaveBeenCalled();
    expect(screen.queryByText(/件を取得しました/)).not.toBeInTheDocument();
    await waitFor(() => expect(button("データを取得")).toBeEnabled());
  });

  it("id・属性の値が無い行は、行番号の id を付け、属性を付けずに送る", async () => {
    jest.mocked(importSpreadsheet).mockResolvedValue(undefined);
    jest.mocked(getSpreadsheetData).mockResolvedValue({
      comments: [
        { comment: "一つ目の意見", attribute_地域: "東京" },
        { comment: "二つ目の意見", attribute_地域: null },
      ],
    });
    await renderPage();
    await openTab("Googleスプレッドシート");
    type(urlInput(), "https://docs.google.com/spreadsheets/d/x");
    click(button("データを取得"));
    click(await waitFor(() => activePanel().getByLabelText("attribute_地域")));

    const { comments } = await create();
    expect(comments).toEqual([
      { id: "spreadsheet-1", comment: "一つ目の意見", source: null, url: null, attribute_地域: "東京" },
      { id: "spreadsheet-2", comment: "二つ目の意見", source: null, url: null },
    ]);
  });
});

it("CSV を選んだ後に別の入力へ移り、CSV に戻ると、CSV の列とクラスタ数で送る", async () => {
  jest.mocked(importSpreadsheet).mockResolvedValue(undefined);
  jest.mocked(getSpreadsheetData).mockResolvedValue({ comments: Array.from({ length: 1000 }, (_, i) => sheetRow(i)) });
  await renderPage();
  const csv = ["id,意見,年代", ...Array.from({ length: 27 }, (_, i) => `row-${i},CSVの意見${i},30代`)].join("\n");
  fireEvent.change(screen.getByLabelText("CSV"), {
    target: { files: [new File([csv], "住民の声.csv", { type: "text/csv" })] },
  });
  await waitFor(() => expect(activePanel().getByLabelText("コメントカラム選択")).toHaveValue("意見"));

  await openTab("Googleスプレッドシート");
  type(screen.getByPlaceholderText(/docs\.google\.com/), "https://docs.google.com/spreadsheets/d/x");
  click(button("データを取得"));
  expect(await screen.findByText(/データ 1000 件を取得しました/)).toBeVisible();

  await openTab("CSVファイル");
  click(await waitFor(() => activePanel().getByLabelText("年代")));
  await act(async () => {});
  const request = await create();
  expect(request).toMatchObject({ inputType: "file", cluster: [3, 9] });
  expect(request.comments).toHaveLength(27);
  expect(request.comments[0]).toEqual({
    id: "row-0",
    comment: "CSVの意見0",
    source: null,
    url: null,
    attribute_年代: "30代",
  });
});

it("選んだ後に CSV が読めなくなったら、理由を文字で示し、入力した内容を残す", async () => {
  await renderPage();
  type(reportIdInput(), "my-report");
  fireEvent.change(screen.getByLabelText("CSV"), {
    target: { files: [new File(["意見\n駅前の駐輪場を増やしてほしい"], "a.csv", { type: "text/csv" })] },
  });
  await waitFor(() => expect(activePanel().getByLabelText("コメントカラム選択")).toHaveValue("意見"));

  // ファイルが書き換えられた時などに、ブラウザが読み取りに失敗した状態にする
  const read = jest.spyOn(FileReader.prototype, "readAsArrayBuffer").mockImplementation(function (this: FileReader) {
    setTimeout(() => this.onerror?.(new ProgressEvent("error") as ProgressEvent<FileReader>));
  });
  try {
    click(button("作成前の確認へ"));
    // 文字列でない description を渡すと、トーストの描画で画面全体が壊れる
    await waitFor(() =>
      expect(errorToasts()).toEqual([
        expect.objectContaining({
          title: "データの読み込みに失敗しました",
          description: "ファイルを読み取れませんでした。ファイルを選択し直してください。",
        }),
      ]),
    );
  } finally {
    read.mockRestore();
  }
  expect(reportIdInput()).toHaveValue("my-report");
  await waitFor(() => expect(button("作成前の確認へ")).toBeEnabled());
  expect(createReport).not.toHaveBeenCalled();
});

it("CSV とスプレッドシートを行き来しても、移動元で選んだ属性列を引き継がない", async () => {
  jest.mocked(importSpreadsheet).mockResolvedValue(undefined);
  jest.mocked(getSpreadsheetData).mockResolvedValue({ comments: [{ ...sheetRow(1), attribute_職業: "会社員" }] });
  await renderPage();
  const csv = "意見,attribute_地域\n駅前の駐輪場を増やしてほしい,大阪";
  fireEvent.change(screen.getByLabelText("CSV"), {
    target: { files: [new File([csv], "a.csv", { type: "text/csv" })] },
  });
  await waitFor(() => expect(activePanel().getByLabelText("コメントカラム選択")).toHaveValue("意見"));

  await openTab("Googleスプレッドシート");
  type(screen.getByPlaceholderText(/docs\.google\.com/), "https://docs.google.com/spreadsheets/d/x");
  click(button("データを取得"));
  click(await waitFor(() => activePanel().getByLabelText("attribute_職業")));
  click(activePanel().getByLabelText("attribute_地域"));

  // 両方にある列（地域）も、CSV に無い列（職業）も、選んだことにしない
  await openTab("CSVファイル");
  const csvRegion = await waitFor(() => activePanel().getByLabelText("attribute_地域"));
  expect(csvRegion).not.toBeChecked();
  click(button("作成前の確認へ"));
  expect(await screen.findByText("属性列：なし")).toBeVisible();
  click(button("設定に戻る"));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

  // 逆向き（CSV で選んでから、取り込み済みのスプレッドシートへ）も同じ
  click(csvRegion);
  expect(csvRegion).toBeChecked();
  await openTab("Googleスプレッドシート");
  expect(await waitFor(() => activePanel().getByLabelText("attribute_地域"))).not.toBeChecked();
  const { comments } = await create();
  expect(comments).toEqual([{ id: "s-1", comment: "シートの意見 1", source: "sheet", url: null }]);
});

describe("意見グループ数の欄", () => {
  /** 入力を 1 件ずつ取り込んで、そのタブを開いたままにする */
  const sources: [string, () => Promise<void>][] = [
    [
      "CSVファイル",
      async () => {
        fireEvent.change(screen.getByLabelText("CSV"), {
          target: { files: [new File(["意見\n駅前の駐輪場を増やしてほしい"], "a.csv", { type: "text/csv" })] },
        });
        await waitFor(() => expect(activePanel().getByLabelText("コメントカラム選択")).toHaveValue("意見"));
      },
    ],
    [
      "Googleスプレッドシート",
      async () => {
        jest.mocked(importSpreadsheet).mockResolvedValue(undefined);
        jest.mocked(getSpreadsheetData).mockResolvedValue({ comments: [sheetRow(1)] });
        await openTab("Googleスプレッドシート");
        type(screen.getByPlaceholderText(/docs\.google\.com/), "https://docs.google.com/spreadsheets/d/x");
        click(button("データを取得"));
        await screen.findByText(/データ 1 件を取得しました/);
      },
    ],
    [
      "Polis",
      async () => {
        await openTab("Polis");
        const csv = "comment-id,agrees,disagrees,moderated,comment-body\n1,3,2,1,分析対象";
        fireEvent.change(screen.getByLabelText("コメント（comments.csv）"), {
          target: { files: [new File([csv], "comments.csv", { type: "text/csv" })] },
        });
        await screen.findByText(/分析対象 1 件/);
      },
    ],
    [
      "プラグイン",
      async () => {
        jest.mocked(importPluginData).mockResolvedValue({
          success: true,
          comments: [pluginRow(1)],
          commentCount: 1,
          error: null,
          filePath: null,
        });
        await openTab("YouTube");
        type(screen.getByLabelText("YouTube URL"), "https://example.com/video");
        click(button("インポート"));
        await screen.findByText("インポート完了");
      },
    ],
  ];

  it.each(sources)("%s：階層クラスタリングでは出す", async (_, load) => {
    await renderPage();
    await load();
    expect(screen.getAllByText("意見グループ数設定").length).toBeGreaterThan(0);
    click(button("作成前の確認へ"));
    expect(await screen.findByText("クラスタ数：第1階層 2 / 第2階層 4")).toBeVisible();
  });

  it.each(sources)("%s：グループ数の指定が効かない LLM 直接グルーピングでは出さない", async (_, load) => {
    window.localStorage.setItem("kouchou_ai_analysis_mode", JSON.stringify("llm_grouping"));
    await renderPage();
    await load();
    expect(screen.queryByText("意見グループ数設定")).not.toBeInTheDocument();
    // 確認画面でも、使わない数や、その数を直すよう求める警告を出さない
    click(button("作成前の確認へ"));
    expect(await screen.findByRole("dialog")).toBeVisible();
    expect(screen.queryByText(/クラスタ数/)).not.toBeInTheDocument();
  });
});
