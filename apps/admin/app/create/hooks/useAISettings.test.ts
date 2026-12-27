import { act, renderHook, waitFor } from "@testing-library/react";
import { useLayoutEffect, useRef } from "react";
import { useAISettings } from "./useAISettings";

const serverCatalog = require("../../../../api/src/services/model_catalog.json");
beforeEach(() => {
  window.localStorage.clear();
  global.fetch = jest.fn(async (url) => {
    const provider = new URL(String(url), "http://localhost").searchParams.get("provider");
    return {
      ok: true,
      json: async () =>
        provider === "local"
          ? [{ value: "llama3", label: "Llama 3", available: true, verified: false }]
          : serverCatalog.filter((row: { provider: string }) => row.provider === provider),
    } as Response;
  });
});

it.each([
  ["gemini", "gemini-1.5-pro", "gemini-3.8-flash"],
  ["gemini", "gemini-2.5-flash", "gemini-3.5-flash-lite"],
  ["openai", "o3-mini", "gpt-5.6-luna"],
  ["openai", "gpt-4o-mini", "gpt-5.6-luna"],
])("保存済みの提供終了モデル %s/%s を置換せず再選択を求める", async (provider, model, replacement) => {
  window.localStorage.setItem("kouchou_ai_provider", JSON.stringify(provider));
  window.localStorage.setItem("kouchou_ai_model", JSON.stringify(model));
  const { result } = renderHook(() => useAISettings());
  await waitFor(() => expect(result.current.modelError).toContain("再選択"));
  expect(result.current.model).toBe(model);
  act(() =>
    result.current.handleModelChange({ target: { value: replacement } } as React.ChangeEvent<HTMLSelectElement>),
  );
  expect(result.current.modelError).toBe("");
});

it("OpenAIの新規作成では GPT-5.6 Luna が初期値になる", async () => {
  const { result } = renderHook(() => useAISettings());
  await waitFor(() => expect(result.current.model).toBe("gpt-5.6-luna"));
  expect(result.current.modelError).toBe("");
});

it("Geminiの新規作成では Gemini 3.5 Flash-Lite が初期値になる", async () => {
  window.localStorage.setItem("kouchou_ai_provider", JSON.stringify("gemini"));
  const { result } = renderHook(() => useAISettings());
  await waitFor(() => expect(result.current.model).toBe("gemini-3.5-flash-lite"));
  expect(result.current.modelError).toBe("");
});

it("未検証モデルを保存して再読込しても選択可能", async () => {
  window.localStorage.setItem("kouchou_ai_provider", JSON.stringify("gemini"));
  window.localStorage.setItem("kouchou_ai_model", JSON.stringify("gemini-3.8-flash"));
  const { result } = renderHook(() => useAISettings());
  await waitFor(() => expect(result.current.modelError).toBe(""));
  expect(result.current.model).toBe("gemini-3.8-flash");
  expect(result.current.getCurrentModels().find((m) => m.value === result.current.model)?.verified).toBe(false);
});

it("LocalLLMを自動取得し、接続先変更時は古い選択を勝手に置換しない", async () => {
  const { result } = renderHook(() => useAISettings());
  act(() =>
    result.current.handleProviderChange({ target: { value: "local" } } as React.ChangeEvent<HTMLSelectElement>),
  );
  await waitFor(() => expect(result.current.model).toBe("llama3"));
  expect(result.current.isEmbeddedAtLocal).toBe(true);
  (global.fetch as jest.Mock).mockResolvedValue({
    ok: true,
    json: async () => [{ value: "other", label: "Other", available: true }],
  });
  act(() => result.current.setLocalLLMAddress("new-host:1234"));
  await waitFor(() => expect(result.current.getCurrentModels().some((m) => m.value === "other")).toBe(true));
  expect(result.current.model).toBe("llama3");
  expect(result.current.modelError).toContain("再選択");
});

it("一覧取得失敗を表示し再取得できる", async () => {
  (global.fetch as jest.Mock).mockRejectedValueOnce(new Error("offline"));
  const { result } = renderHook(() => useAISettings());
  await waitFor(() => expect(result.current.modelError).toContain("取得できません"));
  act(() => result.current.reloadModels());
  await waitFor(() => expect(result.current.modelError).toBe(""));
});

type Hook = { current: ReturnType<typeof useAISettings> };
const select = (value: string) => ({ target: { value } }) as React.ChangeEvent<HTMLSelectElement>;
const stored = (key: string) => JSON.parse(window.localStorage.getItem(`kouchou_ai_${key}`) ?? "null");
const respond = (models: unknown) =>
  (global.fetch as jest.Mock).mockResolvedValue({ ok: true, json: async () => models } as Response);
const requestedUrls = () =>
  (global.fetch as jest.Mock).mock.calls.map(([url]) => new URL(String(url), "http://localhost"));

const chat = { value: "chat-a", label: "Chat A", available: true, price: { input: 1, output: 2 } };
const embedding = {
  value: "embed-a",
  label: "Embed A",
  kind: "embedding",
  available: true,
  price: { input: 3, output: 0 },
};

describe("設定の保存と復元", () => {
  const changeAll = (result: Hook) =>
    act(() => {
      result.current.handleProviderChange(select("openrouter"));
      result.current.handleModelChange(select("chat-a"));
      result.current.handleEmbeddingModelChange(select("embed-a"));
      result.current.handleAnalysisModeChange(select("llm_grouping"));
      result.current.handleWorkersChange(7);
      result.current.handleEnableSourceLinkChange(true);
      result.current.setIsEmbeddedAtLocal(true);
      result.current.setLocalLLMAddress("llm:1234");
      result.current.handlePubcomModeChange(false);
      result.current.handleEnableOriginalCommentsChange(true);
      result.current.handleUserApiKeyChange({ target: { value: "sk-secret" } } as React.ChangeEvent<HTMLInputElement>);
    });

  it("選んだ設定を次に開いた時に戻す。API キーと元コメントの公開は引き継がない", async () => {
    respond([chat, embedding]);
    const first = renderHook(() => useAISettings());
    changeAll(first.result);
    expect(first.result.current).toMatchObject({
      userApiKey: "sk-secret",
      enableOriginalComments: true,
      isPubcomMode: false,
    });
    await waitFor(() => expect(first.result.current.modelError).toBe(""));
    first.unmount();
    expect(JSON.stringify({ ...window.localStorage })).not.toContain("sk-secret");

    const { result } = renderHook(() => useAISettings());
    expect(result.current).toMatchObject({
      provider: "openrouter",
      model: "chat-a",
      embeddingModel: "embed-a",
      analysisMode: "llm_grouping",
      workers: 7,
      enableSourceLink: true,
      isEmbeddedAtLocal: true,
      localLLMAddress: "llm:1234",
      userApiKey: "",
      enableOriginalComments: false,
      isPubcomMode: true,
    });
    await waitFor(() => expect(result.current.modelError).toBe(""));
  });

  it("初めて開いた時は、公開範囲を広げる設定を OFF にして始める", async () => {
    const { result } = renderHook(() => useAISettings());
    expect(result.current).toMatchObject({
      provider: "openai",
      analysisMode: "hierarchical",
      workers: 30,
      enableSourceLink: false,
      enableOriginalComments: false,
      isEmbeddedAtLocal: false,
      userApiKey: "",
    });
    await waitFor(() => expect(result.current.modelError).toBe(""));
  });

  it("保存された値が壊れていても、既定値で開ける", async () => {
    const error = jest.spyOn(console, "error").mockImplementation(() => {});
    window.localStorage.setItem("kouchou_ai_provider", "{broken");
    const { result } = renderHook(() => useAISettings());
    expect(result.current.provider).toBe("openai");
    await waitFor(() => expect(result.current.modelError).toBe(""));
    error.mockRestore();
  });

  it("リセットすると、画面と保存の両方を既定値へ戻し、API キーを消す", async () => {
    respond([chat, embedding]);
    const { result } = renderHook(() => useAISettings());
    changeAll(result);
    await waitFor(() => expect(result.current.modelError).toBe(""));
    act(() => result.current.resetAISettings());
    await waitFor(() => expect(result.current.modelError).toBe(""));
    expect(result.current).toMatchObject({
      provider: "openai",
      analysisMode: "hierarchical",
      workers: 30,
      enableSourceLink: false,
      enableOriginalComments: false,
      isEmbeddedAtLocal: false,
      isPubcomMode: true,
      userApiKey: "",
    });
    expect(result.current.localLLMAddress).not.toBe("llm:1234");
    expect([stored("provider"), stored("workers"), stored("analysis_mode")]).toEqual(["openai", 30, "hierarchical"]);
    expect([stored("enable_source_link"), stored("is_embedded_at_local")]).toEqual([false, false]);
  });
});

it("並列実行数は 1〜100 に収める", async () => {
  const { result } = renderHook(() => useAISettings());
  act(() => result.current.handleWorkersChange(0));
  expect(result.current.workers).toBe(1);
  act(() => result.current.decreaseWorkers());
  expect(result.current.workers).toBe(1);
  act(() => result.current.increaseWorkers());
  expect(result.current.workers).toBe(2);
  act(() => result.current.handleWorkersChange(101));
  expect(result.current.workers).toBe(100);
  act(() => result.current.increaseWorkers());
  expect(result.current.workers).toBe(100);
  act(() => result.current.decreaseWorkers());
  expect(result.current.workers).toBe(99);
  await waitFor(() => expect(result.current.modelError).toBe(""));
});

describe("モデル一覧の取得", () => {
  it("LocalLLM の時だけ、前後の空白を除いた接続先を付けて問い合わせる", async () => {
    window.localStorage.setItem("kouchou_ai_local_llm_address", JSON.stringify(" llm:1234 "));
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.modelError).toBe(""));
    expect(requestedUrls().map((url) => url.search)).toEqual(["?provider=openai"]);
    expect(result.current.requiresConnectionSettings()).toBe(false);
    expect(result.current.isEmbeddedAtLocalDisabled()).toBe(false);

    act(() => result.current.handleProviderChange(select("local")));
    await waitFor(() => expect(result.current.model).toBe("llama3"));
    const last = requestedUrls().at(-1);
    expect([last?.pathname, last?.searchParams.get("provider"), last?.searchParams.get("address")]).toEqual([
      "/api/admin/models",
      "local",
      "llm:1234",
    ]);
    expect(result.current.requiresConnectionSettings()).toBe(true);
    expect(result.current.isEmbeddedAtLocalDisabled()).toBe(true);
  });

  it("LocalLLM のモデル取得ボタンで、同じ接続先へもう一度問い合わせる", async () => {
    window.localStorage.setItem("kouchou_ai_provider", JSON.stringify("local"));
    (global.fetch as jest.Mock).mockRejectedValueOnce(new Error("offline"));
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.modelError).toContain("取得できません"));
    await act(async () => {
      await result.current.fetchLocalLLMModels();
    });
    await waitFor(() => expect(result.current.modelError).toBe(""));
    expect(result.current.model).toBe("llama3");
  });

  it.each([
    ["HTTP エラー", { ok: false, status: 502, json: async () => [chat] }],
    ["配列でない応答", { ok: true, json: async () => ({ detail: "x" }) }],
  ])("%sを、使えるモデル一覧として扱わない", async (_, response) => {
    (global.fetch as jest.Mock).mockResolvedValue(response as unknown as Response);
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.modelError).toContain("取得できません"));
    expect(result.current.model).toBe("");
    expect(result.current.embeddingModelError).toContain("取得できません");
  });

  it("プロバイダーを変えた後に、前のプロバイダーの遅い応答が届いても使わない", async () => {
    let finishOpenAI!: (response: Response) => void;
    (global.fetch as jest.Mock).mockImplementation((url) =>
      String(url).includes("openai")
        ? new Promise((resolve) => {
            finishOpenAI = resolve;
          })
        : Promise.resolve({ ok: true, json: async () => [{ ...chat, value: "gemini-x" }] }),
    );
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(1));
    expect(result.current.modelError).toContain("取得中");
    act(() => result.current.handleProviderChange(select("gemini")));
    await waitFor(() => expect(result.current.model).toBe("gemini-x"));
    await act(async () => finishOpenAI({ ok: true, json: async () => [chat] } as Response));
    expect(result.current.model).toBe("gemini-x");
    expect(result.current.getCurrentModels().map((option) => option.value)).toEqual(["gemini-x"]);
  });
});

describe("モデルと埋め込みモデルの選択", () => {
  it("種別ごとに、利用できる先頭のモデルを初期値にする", async () => {
    respond([
      { ...embedding, value: "embed-old", available: false },
      { ...chat, value: "chat-old", available: false },
      embedding,
      chat,
    ]);
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.model).toBe("chat-a"));
    expect(result.current.embeddingModel).toBe("embed-a");
    expect(result.current.modelError).toBe("");
    expect(result.current.embeddingModelError).toBe("");
    expect(result.current.isEmbeddingModelDisabled()).toBe(false);
    expect(result.current.getCurrentEmbeddingModels().map((option) => option.value)).toEqual(["embed-old", "embed-a"]);
    expect(result.current.selectedPrices).toEqual({ chat: chat.price, embedding: embedding.price });
  });

  it("保存済みの選択が一覧に無ければ、選べない項目として残して再選択を求める", async () => {
    window.localStorage.setItem("kouchou_ai_model", JSON.stringify("chat-gone"));
    window.localStorage.setItem("kouchou_ai_embedding_model", JSON.stringify("embed-gone"));
    respond([chat, embedding]);
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.modelError).toContain("再選択"));
    expect(result.current.embeddingModelError).toContain("再選択");
    expect(result.current.getCurrentModels()[0]).toMatchObject({ value: "chat-gone", available: false });
    expect(result.current.getCurrentEmbeddingModels()[0]).toMatchObject({ value: "embed-gone", available: false });
    expect(result.current.selectedPrices).toEqual({ chat: null, embedding: null });
    act(() => result.current.handleEmbeddingModelChange(select("embed-a")));
    expect(result.current.embeddingModelError).toBe("");
  });

  it("埋め込みモデルが無いプロバイダーでは、サーバ内埋め込みを使うまで進めない", async () => {
    respond([chat]);
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.model).toBe("chat-a"));
    expect(result.current.embeddingModelError).toContain("サーバ内埋め込み");
    act(() => result.current.setIsEmbeddedAtLocal(true));
    expect(result.current.embeddingModelError).toBe("");
    expect(result.current.isEmbeddingModelDisabled()).toBe(true);
  });

  it("Azure はサーバー設定のモデルを使うので、選択を求めず、単価は一覧の先頭を使う", async () => {
    window.localStorage.setItem("kouchou_ai_provider", JSON.stringify("azure"));
    window.localStorage.setItem("kouchou_ai_model", JSON.stringify("another"));
    respond([chat, embedding]);
    const { result } = renderHook(() => useAISettings());
    await waitFor(() => expect(result.current.modelError).toBe(""));
    expect(result.current.isEmbeddingModelDisabled()).toBe(true);
    expect(result.current.embeddingModel).toBe("");
    expect(result.current.selectedPrices).toEqual({ chat: chat.price, embedding: null });
  });
});

describe("復元するモデルと、モデル一覧の届く順番", () => {
  const catalog = [
    { ...chat, value: "first" },
    { ...chat, value: "original" },
  ];
  type Settings = ReturnType<typeof useAISettings>;
  // 再利用画面が、元のレポートの設定を反映する時と同じ呼び方
  const restore = (settings: Settings, provider: string) => {
    settings.handleProviderChange(select(provider));
    settings.handleModelChange(select("original"));
  };
  const listed = (settings: Settings) => settings.getCurrentModels().some((option) => option.value === "first");

  /** when が初めて真になった描画の直後（useEffect が動く前）に、元の設定を反映する */
  const renderAndRestore = (provider: string, when: (settings: Settings) => boolean) =>
    renderHook(() => {
      const settings = useAISettings();
      const restored = useRef(false);
      useLayoutEffect(() => {
        if (restored.current || !when(settings)) return;
        restored.current = true;
        restore(settings, provider);
      });
      return { ...settings, restored: restored.current };
    });

  describe.each(["openai", "gemini"])("元のプロバイダーが %s", (provider) => {
    it.each<[string, (settings: Settings) => boolean]>([
      ["一覧より先に", (settings) => !listed(settings)],
      ["一覧が届いてから、先頭のモデルが選ばれるまでの間に", (settings) => listed(settings) && settings.model === ""],
      ["先頭のモデルが選ばれた後に", (settings) => settings.model === "first"],
    ])("%s元の設定が届いても、元のモデルが残る", async (_, when) => {
      respond(catalog);
      const { result } = renderAndRestore(provider, when);
      await waitFor(() => expect(result.current).toMatchObject({ restored: true, provider, modelError: "" }));
      expect(result.current.model).toBe("original");
      expect(stored("model")).toBe("original");
    });
  });
});
