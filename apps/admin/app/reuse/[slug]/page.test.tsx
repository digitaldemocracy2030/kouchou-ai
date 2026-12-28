import { duplicateReport } from "@/app/_components/ReportCard/DuplicateReportDialog/actions";
import { system } from "@/components/theme/system";
import { toaster } from "@/components/ui/toaster";
import { ChakraProvider } from "@chakra-ui/react";
import { act, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Page from "./page";

jest.mock("@/app/_components/ReportCard/DuplicateReportDialog/actions", () => ({ duplicateReport: jest.fn() }));
const mockPush = jest.fn();
jest.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
jest.mock("@/components/Header", () => ({ Header: () => null }));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));
// lucide-react は ESM のみ配布のため空コンポーネントに差し替える
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));
jest.mock("@/app/create/components/EnvironmentCheckDialog/EnvironmentCheckDialog", () => ({
  EnvironmentCheckDialog: () => null,
}));

// 画面全体を描くので、混んだ環境でも時間切れにならないようにする
jest.setTimeout(15000);
configure({ asyncUtilTimeout: 5000 });

const sourceConfig = {
  question: "元の問い",
  intro: "",
  provider: "openai",
  model: "gpt-5.6-luna",
  analysis_mode: "llm_grouping",
  llm_grouping: { discovery_sample_size: 200, assignment_batch_size: 40 },
  hierarchical_clustering: { cluster_nums: [3, 6] },
};

beforeEach(() => {
  jest.clearAllMocks();
  window.localStorage.clear();
  global.fetch = jest.fn(async (url) => {
    if (String(url).includes("/config")) {
      return { ok: true, json: async () => ({ config: sourceConfig }) } as Response;
    }
    return {
      ok: true,
      json: async () => [{ value: sourceConfig.model, label: "Luna", available: true, verified: true }],
    } as Response;
  });
  jest.mocked(duplicateReport).mockResolvedValue({ success: true, slug: "src-copy" });
});

it("再利用元の分析方式を表示し、override に含まれない分析方式は変更できない", async () => {
  const user = userEvent.setup();
  render(
    <ChakraProvider value={system}>
      <Page params={Promise.resolve({ slug: "src" })} />
    </ChakraProvider>,
  );

  await waitFor(() => expect(screen.getByRole("button", { name: "再利用を開始" })).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "レポート生成設定" }));

  const mode = await screen.findByRole("combobox", { name: "分析方式" });
  expect(mode).toHaveValue("llm_grouping");
  expect(mode).toBeDisabled();
  expect(screen.getByText(/再利用元レポートの分析方式を引き継ぎます/)).toBeInTheDocument();
});

it("再利用元の件数を表示し、全件一括へ切り替えて再利用できる", async () => {
  const user = userEvent.setup();
  render(
    <ChakraProvider value={system}>
      <Page params={Promise.resolve({ slug: "src" })} />
    </ChakraProvider>,
  );
  const start = screen.getByRole("button", { name: "再利用を開始" });
  await waitFor(() => expect(start).toBeEnabled());
  await user.click(screen.getByRole("button", { name: "レポート生成設定" }));

  expect(await screen.findByRole("spinbutton", { name: "分類枠を作るサンプル数" })).toHaveValue(200);
  expect(screen.getByRole("spinbutton", { name: "割り当て1回あたりの件数" })).toHaveValue(40);
  await user.click(screen.getByRole("checkbox", { name: "全件を一度に読む（Long Context）" }));
  fireEvent.click(start);

  expect(duplicateReport).toHaveBeenCalledWith(
    "src",
    expect.objectContaining({
      overrides: expect.objectContaining({ llm_grouping: { use_all_arguments: true } }),
    }),
  );
});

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

describe("再利用元の設定の引き継ぎと変更", () => {
  const fullConfig = {
    question: "元の問い",
    intro: "元の概要",
    provider: "openai",
    model: "gpt-a",
    analysis_mode: "hierarchical",
    is_pubcom: false,
    enable_source_link: true,
    enable_original_comments: true,
    is_embedded_at_local: true,
    local_llm_address: "llm:1234",
    extraction: { prompt: "元の抽出", workers: 7 },
    hierarchical_clustering: { cluster_nums: [10, 100] },
    hierarchical_initial_labelling: { prompt: "元の初期ラベリング" },
    hierarchical_merge_labelling: { prompt: "元の統合ラベリング" },
    hierarchical_overview: { prompt: "元の要約" },
  };
  const models = [
    // 未選択の時に自動で選ばれる先頭のモデルは、再利用元と違うモデルにしておく
    { value: "gpt-b", label: "GPT B", available: true, verified: true },
    { value: "gpt-a", label: "GPT A", available: true, verified: true },
  ];

  // モデル一覧は、設定が画面に反映された後（openPage が releaseModels を呼んだ後）に届く
  let releaseModels: () => void;
  const respondConfig = (response: unknown, respondModels: () => unknown = () => models) => {
    const released = new Promise<void>((resolve) => {
      releaseModels = resolve;
    });
    global.fetch = jest.fn(async (url) => {
      if (String(url).includes("/config")) return response as Response;
      await released;
      return { ok: true, json: async () => respondModels() } as Response;
    });
  };
  const startButton = () => screen.getByText("再利用を開始", { selector: "button" });
  const change = (label: string, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });

  /** 元の設定が画面に出て、モデル一覧はまだ届いていないところまで進める */
  const openWithoutModels = async (config: unknown = fullConfig, respondModels?: () => unknown) => {
    respondConfig({ ok: true, json: async () => ({ config }) }, respondModels);
    render(
      <ChakraProvider value={system}>
        <Page params={Promise.resolve({ slug: "src" })} />
      </ChakraProvider>,
    );
    await waitFor(() => expect(screen.getByLabelText("タイトル（省略可）")).toHaveValue("元の問い"));
  };
  const openPage = async (config?: unknown) => {
    await openWithoutModels(config);
    await act(async () => releaseModels());
    await waitFor(() => expect(startButton()).toBeEnabled());
    fireEvent.click(screen.getByText("レポート生成設定", { selector: "button" }));
    await screen.findByLabelText("抽出プロンプト");
  };
  const submit = async () => {
    fireEvent.click(startButton());
    await waitFor(() => expect(duplicateReport).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(toaster.create).toHaveBeenCalled());
    return jest.mocked(duplicateReport).mock.calls[0];
  };

  it("何も変えなければ、元の設定を画面に出し、上書きを送らない", async () => {
    // 前に別のレポートを作った時の設定がブラウザに残っていても、再利用元の設定が優先される
    window.localStorage.setItem("kouchou_ai_provider", JSON.stringify("gemini"));
    window.localStorage.setItem("kouchou_ai_model", JSON.stringify("gemini-x"));
    window.localStorage.setItem("kouchou_ai_workers", "99");
    window.localStorage.setItem("kouchou_ai_analysis_mode", JSON.stringify("llm_grouping"));
    await openPage();
    expect(global.fetch).toHaveBeenCalledWith("/api/admin/reports/src/config", expect.anything());
    expect(screen.getByLabelText("タイトル（省略可）")).toHaveValue("元の問い");
    expect(screen.getByLabelText("調査概要（省略可）")).toHaveValue("元の概要");
    expect(screen.getByLabelText("分析方式")).toHaveValue("hierarchical");
    await waitFor(() => expect(screen.getByLabelText("AIモデル")).toHaveValue("gpt-a"));
    expect(screen.getByLabelText("並列実行数")).toHaveValue(7);
    expect(screen.getByLabelText("csv出力モード")).not.toBeChecked();
    expect(screen.getByLabelText("ソースリンク機能を有効にする")).toBeChecked();
    expect(screen.getByLabelText("元コメントの本文を公開レポートに含める")).toBeChecked();
    expect(screen.getByLabelText("埋め込み処理をサーバ内で行う")).toBeChecked();
    expect(screen.getByLabelText("抽出プロンプト")).toHaveValue("元の抽出");
    expect(screen.getByLabelText("初期ラベリングプロンプト")).toHaveValue("元の初期ラベリング");
    expect(screen.getByLabelText("統合ラベリングプロンプト")).toHaveValue("元の統合ラベリング");
    expect(screen.getByLabelText("要約プロンプト")).toHaveValue("元の要約");

    const [slug, params] = await submit();
    expect(slug).toBe("src");
    expect(params).toEqual({
      newSlug: expect.stringMatching(/^src-copy-\d{8}$/),
      reuseEnabled: true,
      overrides: undefined,
      userApiKey: undefined,
    });
    expect(toaster.create).toHaveBeenCalledWith(expect.objectContaining({ type: "success" }));
    expect(mockPush).toHaveBeenCalledWith("/");
  });

  it("モデル一覧の取得中は開始できず、届いたら元のモデルのまま開始できる", async () => {
    await openWithoutModels();
    expect(screen.getByRole("status")).toHaveTextContent("モデル一覧を取得中です。");
    expect(startButton()).toBeDisabled();
    fireEvent.click(startButton());
    expect(duplicateReport).not.toHaveBeenCalled();

    await act(async () => releaseModels());
    await waitFor(() => expect(startButton()).toBeEnabled());
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  // 何も変えない再利用でも、要約は必ず作り直すのでモデルを使う
  it.each([
    ["一覧に無い", []],
    ["提供終了", [{ value: "gpt-a", label: "GPT A", available: false, deprecated: true }]],
  ])("元のモデルが%s時は、理由を示して止め、選び直すと開始できる", async (_, rows) => {
    await openWithoutModels(fullConfig, () => [models[0], ...rows]);
    await act(async () => releaseModels());
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("モデルを再選択してください"));
    expect(startButton()).toBeDisabled();

    fireEvent.click(screen.getByText("レポート生成設定", { selector: "button" }));
    fireEvent.change(await screen.findByLabelText("AIモデル"), { target: { value: "gpt-b" } });
    await waitFor(() => expect(startButton()).toBeEnabled());
    const [, params] = await submit();
    expect(params.overrides).toEqual({ model: "gpt-b" });
  });

  it("選べるモデルが 1 つも無ければ、空のモデルを送らない", async () => {
    await openWithoutModels({ ...fullConfig, provider: "azure", model: "" }, () => []);
    await act(async () => releaseModels());
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("モデルを再選択してください"));
    expect(startButton()).toBeDisabled();
  });

  it("モデル一覧を取得できない時は、理由を示して止め、取得し直せる", async () => {
    let offline = true;
    await openWithoutModels(fullConfig, () => (offline ? { detail: "error" } : models));
    await act(async () => releaseModels());
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("モデル一覧を取得できませんでした"));
    expect(startButton()).toBeDisabled();
    offline = false;
    fireEvent.click(screen.getByText("モデル一覧を再取得", { selector: "button" }));
    await waitFor(() => expect(startButton()).toBeEnabled());
  });

  it("Azure はサーバー設定のモデルを使うので、元のモデル名が一覧に無くても開始できる", async () => {
    await openPage({ ...fullConfig, provider: "azure", model: "old-deployment" });
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  /** 意見グループ数の欄（第1階層、第2階層） */
  const clusterInputs = () => {
    const field = screen.getByText("意見グループ数設定").parentElement as HTMLElement;
    return within(field).getAllByRole("spinbutton");
  };

  it.each([
    ["意見の少ないレポート", [3, 9], [3, 9]],
    ["第2階層が第1階層の2倍", [3, 6], [3, 6]],
    ["最小", [2, 4], [2, 4]],
    ["第2階層が2倍に満たない（CLI で作った設定など）", [4, 6], [4, 6]],
    ["画面で選べる範囲より多い", [50, 2000], [50, 2000]],
    ["3 階層", [3, 9, 27], [3, 9]],
    ["1 階層だけ", [3], [3, 10]],
    ["グループ数の記録が無い", null, [5, 50]],
  ])("意見グループ数を変えなければ、元の数を見せ、上書きを送らない（%s）", async (_, cluster_nums, shown) => {
    await openPage({ ...fullConfig, hierarchical_clustering: { cluster_nums } });
    expect(clusterInputs().map((input) => (input as HTMLInputElement).valueAsNumber)).toEqual(shown);
    expect(screen.queryByText(/自動調整されました/)).not.toBeInTheDocument();
    expect(screen.getByText(/初期値は再利用元のレポートと同じ/)).toBeInTheDocument();
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  it("意見グループ数の欄を触って離れただけでは、数を変えない", async () => {
    await openPage({ ...fullConfig, hierarchical_clustering: { cluster_nums: [4, 6] } });
    for (const input of clusterInputs()) {
      fireEvent.focus(input);
      fireEvent.blur(input);
    }
    expect(clusterInputs().map((input) => (input as HTMLInputElement).valueAsNumber)).toEqual([4, 6]);
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  it("LLM 直接グルーピングでは、結果に効かない意見グループ数の欄を出さない", async () => {
    await openPage({ ...fullConfig, analysis_mode: "llm_grouping", hierarchical_clustering: null });
    expect(screen.queryByText("意見グループ数設定")).not.toBeInTheDocument();
  });

  it("意見グループ数を変えると、見えている数を上書きとして送る", async () => {
    await openPage({ ...fullConfig, hierarchical_clustering: { cluster_nums: [3, 9] } });
    const [lv1, lv2] = clusterInputs();
    fireEvent.change(lv1, { target: { value: "6" } });
    fireEvent.blur(lv1);
    // 第2階層は第1階層の2倍以上に直され、直したことが見える
    await waitFor(() => expect(lv2).toHaveValue(12));
    expect(screen.getByText(/自動調整されました/)).toBeInTheDocument();
    const [, params] = await submit();
    expect(params.overrides).toEqual({ cluster: [6, 12] });
  });

  it("変えた項目だけを上書きとして送り、API キーは上書きに混ぜない", async () => {
    await openPage();
    change("新しいID（省略可）", "new-id");
    change("タイトル（省略可）", "新しい問い");
    change("調査概要（省略可）", "");
    await screen.findAllByRole("option", { name: "GPT B" });
    change("AIモデル", "gpt-b");
    change("並列実行数", "12");
    change("APIキー", " sk-user ");
    for (const label of [
      "csv出力モード",
      "ソースリンク機能を有効にする",
      "元コメントの本文を公開レポートに含める",
      "埋め込み処理をサーバ内で行う",
    ]) {
      await toggle(label);
    }
    change("抽出プロンプト", "新しい抽出");
    change("初期ラベリングプロンプト", "新しい初期ラベリング");
    change("統合ラベリングプロンプト", "新しい統合ラベリング");
    change("要約プロンプト", "新しい要約");

    const [, params] = await submit();
    expect(params).toEqual({
      newSlug: "new-id",
      reuseEnabled: true,
      userApiKey: "sk-user",
      overrides: {
        question: "新しい問い",
        intro: "",
        model: "gpt-b",
        workers: 12,
        is_pubcom: true,
        enable_source_link: false,
        enable_original_comments: false,
        is_embedded_at_local: false,
        prompt: {
          extraction: "新しい抽出",
          initial_labelling: "新しい初期ラベリング",
          merge_labelling: "新しい統合ラベリング",
          overview: "新しい要約",
        },
      },
    });
  });

  it("LocalLLM に変えると、プロバイダーと接続先を上書きとして送る", async () => {
    await openPage();
    change("AIプロバイダー", "local");
    fireEvent.change(await screen.findByPlaceholderText("ollama:11434"), { target: { value: "new-llm:5678" } });
    await waitForModel("gpt-b");
    const [, params] = await submit();
    expect(params.overrides).toEqual({ provider: "local", model: "gpt-b", local_llm_address: "new-llm:5678" });
  });

  it("LocalLLM を使わない再利用では、ブラウザに残っている接続先を送らない", async () => {
    window.localStorage.setItem("kouchou_ai_local_llm_address", JSON.stringify("my-llm:9999"));
    await openPage({ ...fullConfig, local_llm_address: null });
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  // v2.1.0 より前のレポートの設定には provider が無く、API は openai とみなす
  it.each(["local", "gemini", "azure"])(
    "プロバイダーの記録が無いレポートでは、ブラウザに残っている %s でなく OpenAI として再利用する",
    async (remembered) => {
      window.localStorage.setItem("kouchou_ai_provider", JSON.stringify(remembered));
      window.localStorage.setItem("kouchou_ai_local_llm_address", JSON.stringify("my-llm:9999"));
      const { provider: _, ...oldConfig } = fullConfig;
      await openPage({ ...oldConfig, local_llm_address: null });
      const [, params] = await submit();
      expect(params.overrides).toBeUndefined();
    },
  );

  it("LocalLLM から他のプロバイダーに変えたら、接続先を送らない", async () => {
    await openPage({ ...fullConfig, provider: "local", local_llm_address: "llm:1234" });
    fireEvent.change(screen.getByPlaceholderText("ollama:11434"), { target: { value: "new-llm:5678" } });
    change("AIプロバイダー", "openai");
    await waitForModel("gpt-b");
    const [, params] = await submit();
    expect(params.overrides).toEqual({ provider: "openai", model: "gpt-b" });
  });

  it("プロンプトを 1 つだけ変えたら、残りのプロンプトは送らない", async () => {
    await openPage();
    change("要約プロンプト", "新しい要約");
    const [, params] = await submit();
    expect(params.overrides).toEqual({ prompt: { overview: "新しい要約" } });
  });

  it("LLM 直接グルーピングの件数は、変えた時だけ送り、無効な件数では開始できない", async () => {
    await openPage({ ...fullConfig, analysis_mode: "llm_grouping", llm_grouping: undefined });
    // 件数の記録が無い古いレポートは、作成当時の既定値から始める
    expect(screen.getByLabelText("分類枠を作るサンプル数")).toHaveValue(80);
    expect(screen.getByLabelText("割り当て1回あたりの件数")).toHaveValue(25);
    change("割り当て1回あたりの件数", "0");
    expect(startButton()).toBeDisabled();
    change("割り当て1回あたりの件数", "10");
    const [, params] = await submit();
    expect(params.overrides).toEqual({
      llm_grouping: { discovery_sample_size: 80, assignment_batch_size: 10, use_all_arguments: false },
    });
  });

  it("LLM 直接グルーピングの件数を変えなければ、上書きに含めない", async () => {
    const llm_grouping = { discovery_sample_size: 120, assignment_batch_size: 40 };
    await openPage({ ...fullConfig, analysis_mode: "llm_grouping", llm_grouping });
    const [, params] = await submit();
    expect(params.overrides).toBeUndefined();
  });

  it("使えない ID のままでは開始せず、空欄なら自動生成に任せる", async () => {
    await openPage();
    change("新しいID（省略可）", "Bad ID");
    expect(screen.getByLabelText("新しいID（省略可）")).toHaveAttribute("aria-invalid", "true");
    fireEvent.click(startButton());
    expect(duplicateReport).not.toHaveBeenCalled();
    expect(toaster.create).toHaveBeenCalledWith(
      expect.objectContaining({ type: "error", description: expect.stringContaining("ID") }),
    );
    jest.mocked(toaster.create).mockClear();
    change("新しいID（省略可）", "");
    const [, params] = await submit();
    expect(params.newSlug).toBeUndefined();
  });

  it.each([
    [
      "api が失敗を返した",
      () => jest.mocked(duplicateReport).mockResolvedValue({ success: false, error: "同じIDがあります" }),
    ],
    ["通信に失敗した", () => jest.mocked(duplicateReport).mockRejectedValue(new Error("同じIDがあります"))],
  ])("%s時は理由を示し、一覧へ移らずにやり直せる", async (_, prepare) => {
    await openPage();
    prepare();
    await submit();
    expect(toaster.create).toHaveBeenCalledWith({
      type: "error",
      title: expect.any(String),
      description: "同じIDがあります",
    });
    expect(mockPush).not.toHaveBeenCalled();
    await waitFor(() => expect(startButton()).toBeEnabled());
  });

  it.each([
    [
      "api のエラー",
      { ok: false, json: async () => ({ detail: "レポートが見つかりません" }) },
      "レポートが見つかりません",
    ],
    [
      "JSON でないエラー",
      { ok: false, json: async () => Promise.reject(new Error("bad json")) },
      "設定の取得に失敗しました",
    ],
    ["設定の無い応答", { ok: true, json: async () => ({}) }, "設定の取得に失敗しました"],
  ])("設定を取得できない時（%s）は理由を示し、開始させない", async (_, response, message) => {
    respondConfig(response);
    render(
      <ChakraProvider value={system}>
        <Page params={Promise.resolve({ slug: "src" })} />
      </ChakraProvider>,
    );
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(startButton()).toBeDisabled();
  });
});
