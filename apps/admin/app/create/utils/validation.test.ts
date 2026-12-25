import { isValidId, validateFormValues, validateReportId } from "./validation";

describe("isValidId", () => {
  test("有効なIDの場合はtrueを返す", () => {
    expect(isValidId("example")).toBe(true);
    expect(isValidId("my-report")).toBe(true);
    expect(isValidId("test123")).toBe(true);
    expect(isValidId("report-v2")).toBe(true);
    expect(isValidId("a")).toBe(true);
    expect(isValidId("123")).toBe(true);
  });

  test("無効なIDの場合はfalseを返す", () => {
    expect(isValidId("")).toBe(false);
    expect(isValidId("-example")).toBe(false);
    expect(isValidId("example-")).toBe(false);
    expect(isValidId("Example")).toBe(false);
    expect(isValidId("test_report")).toBe(false);
    expect(isValidId("test report")).toBe(false);
    expect(isValidId("test@example")).toBe(false);
  });

  test("255文字以下の場合はtrueを返す", () => {
    const validId = "a".repeat(255);
    expect(isValidId(validId)).toBe(true);
  });

  test("255文字を超える場合はfalseを返す", () => {
    const invalidId = "a".repeat(256);
    expect(isValidId(invalidId)).toBe(false);
  });
});

describe("validateReportId", () => {
  describe("有効なIDの場合", () => {
    test("有効なIDはisValid: trueを返す", () => {
      const testCases = [
        "example",
        "my-report",
        "test123",
        "report-v2",
        "user-feedback-analysis",
        "a",
        "123",
        "abc-def-ghi",
      ];

      for (const id of testCases) {
        const result = validateReportId(id);
        expect(result).toEqual({ isValid: true });
      }
    });

    test("255文字の場合はisValid: trueを返す", () => {
      const validId = "a".repeat(255);
      const result = validateReportId(validId);
      expect(result).toEqual({ isValid: true });
    });

    test("数字のみのIDは有効", () => {
      expect(validateReportId("123")).toEqual({ isValid: true });
      expect(validateReportId("456789")).toEqual({ isValid: true });
    });

    test("英字のみのIDは有効", () => {
      expect(validateReportId("abc")).toEqual({ isValid: true });
      expect(validateReportId("example")).toEqual({ isValid: true });
    });

    test("英字と数字の組み合わせは有効", () => {
      expect(validateReportId("test123")).toEqual({ isValid: true });
      expect(validateReportId("123test")).toEqual({ isValid: true });
      expect(validateReportId("a1b2c3")).toEqual({ isValid: true });
    });

    test("適切に配置されたハイフンは有効", () => {
      expect(validateReportId("a-b")).toEqual({ isValid: true });
      expect(validateReportId("test-report-123")).toEqual({ isValid: true });
      expect(validateReportId("very-long-report-name-with-many-hyphens")).toEqual({ isValid: true });
    });
  });

  describe("無効なIDの場合", () => {
    test("空文字の場合は適切なエラーメッセージを返す", () => {
      const result = validateReportId("");
      expect(result).toEqual({
        isValid: false,
        errorMessage: "IDを入力してください",
      });
    });

    test("255文字を超える場合は適切なエラーメッセージを返す", () => {
      const invalidId = "a".repeat(256);
      const result = validateReportId(invalidId);
      expect(result).toEqual({
        isValid: false,
        errorMessage: "IDは255文字以内で入力してください",
      });
    });

    test("使用禁止文字が含まれる場合は適切なエラーメッセージを返す", () => {
      const testCases = [
        "Example",
        "test_report",
        "test report",
        "test@example",
        "テスト",
        "test.example",
        "test/example",
      ];

      for (const id of testCases) {
        const result = validateReportId(id);
        expect(result).toEqual({
          isValid: false,
          errorMessage: "IDは英小文字、数字、ハイフンのみ使用できます",
        });
      }
    });

    test("ハイフンで始まる場合は適切なエラーメッセージを返す", () => {
      const result = validateReportId("-example");
      expect(result).toEqual({
        isValid: false,
        errorMessage: "IDはハイフンで始めることができません",
      });
    });

    test("ハイフンで終わる場合は適切なエラーメッセージを返す", () => {
      const result = validateReportId("example-");
      expect(result).toEqual({
        isValid: false,
        errorMessage: "IDはハイフンで終わることができません",
      });
    });
  });
});

describe("validateFormValues", () => {
  test("LocalLLMのモデル自動取得失敗時の再試行案内を返す", () => {
    const result = validateFormValues({
      input: "test-report",
      question: "",
      intro: "",
      clusterLv1: 5,
      clusterLv2: 10,
      model: "llama3.1",
      extractionPrompt: "extract",
      inputType: "file",
      csv: new File(["id,comment\n1,test"], "test.csv", { type: "text/csv" }),
      spreadsheetImported: false,
      selectedCommentColumn: "comment",
      csvColumns: ["id", "comment"],
      provider: "local",
      modelOptions: [],
      pluginImported: false,
      pluginSelectedCommentColumn: "",
    });

    expect(result).toEqual({
      isValid: false,
      errorMessage: "LocalLLMのモデルリストが空です。自動取得に失敗した場合はモデル取得ボタンで再試行してください。",
    });
  });

  test("embeddingModelErrorが設定されている場合はバリデーションエラーを返す", () => {
    const result = validateFormValues({
      input: "test-report",
      question: "",
      intro: "",
      clusterLv1: 5,
      clusterLv2: 10,
      model: "gpt-4o",
      extractionPrompt: "extract",
      inputType: "file",
      csv: new File(["id,comment\n1,test"], "test.csv", { type: "text/csv" }),
      spreadsheetImported: false,
      selectedCommentColumn: "comment",
      csvColumns: ["id", "comment"],
      provider: "openrouter",
      modelOptions: [{ value: "gpt-4o", label: "gpt-4o" }],
      modelError: "",
      embeddingModelError:
        "このプロバイダーでは選択可能な埋め込みモデルがありません。サーバ内埋め込みをご利用ください。",
      pluginImported: false,
      pluginSelectedCommentColumn: "",
    });

    expect(result).toEqual({
      isValid: false,
      errorMessage: "このプロバイダーでは選択可能な埋め込みモデルがありません。サーバ内埋め込みをご利用ください。",
    });
  });

  test("embeddingModelErrorが空の場合はそれを理由にブロックしない", () => {
    const result = validateFormValues({
      input: "test-report",
      question: "",
      intro: "",
      clusterLv1: 5,
      clusterLv2: 10,
      model: "gpt-4o",
      extractionPrompt: "extract",
      inputType: "file",
      csv: new File(["id,comment\n1,test"], "test.csv", { type: "text/csv" }),
      spreadsheetImported: false,
      selectedCommentColumn: "comment",
      csvColumns: ["id", "comment"],
      provider: "openrouter",
      modelOptions: [{ value: "gpt-4o", label: "gpt-4o" }],
      modelError: "",
      embeddingModelError: "",
      pluginImported: false,
      pluginSelectedCommentColumn: "",
    });

    expect(result).toEqual({ isValid: true });
  });

  const valid: Parameters<typeof validateFormValues>[0] = {
    input: "test-report",
    question: "",
    intro: "",
    clusterLv1: 5,
    clusterLv2: 10,
    model: "gpt-4o",
    extractionPrompt: "extract",
    inputType: "file",
    csv: new File(["id,comment\n1,test"], "test.csv", { type: "text/csv" }),
    spreadsheetImported: false,
    selectedCommentColumn: "comment",
    csvColumns: ["id", "comment"],
    pluginSelectedCommentColumn: "",
  };

  test.each<[string, Partial<typeof valid>, string]>([
    ["モデル一覧を取得できていない", { modelError: "モデル一覧を取得できませんでした" }, "モデル一覧"],
    ["ID が空", { input: "" }, "ID"],
    ["ID に使えない文字がある", { input: "Test Report" }, "ID"],
    ["第1階層が 0", { clusterLv1: 0 }, "第1階層"],
    ["第2階層が 0", { clusterLv2: 0 }, "第2階層"],
    ["モデルが未選択", { model: "" }, "モデル"],
    ["抽出プロンプトが空", { extractionPrompt: "" }, "抽出プロンプト"],
    ["コメント列が未選択", { selectedCommentColumn: "" }, "コメントカラム"],
    [
      "プラグインのコメント列が未選択",
      { inputType: "plugin:youtube", pluginImported: true, pluginSelectedCommentColumn: "" },
      "コメントカラム",
    ],
  ])("%s場合は、その項目を示して止める", (_, override, message) => {
    expect(validateFormValues({ ...valid, ...override })).toEqual({
      isValid: false,
      errorMessage: expect.stringContaining(message),
    });
  });

  // 他の入力元の取り込みが済んでいても、選んでいる入力元のデータが無ければ進めない
  const allImported = { polisImported: true, spreadsheetImported: true, pluginImported: true };
  test.each<[string, Partial<typeof valid>, Partial<typeof valid>]>([
    ["file", { csv: null }, {}],
    ["polis", { polisImported: false }, {}],
    ["spreadsheet", { spreadsheetImported: false }, {}],
    ["plugin:youtube", { pluginImported: false }, { pluginSelectedCommentColumn: "comment" }],
  ])("%s を選んでいる時は、その入力元のデータがある時だけ進める", (inputType, missing, extra) => {
    const values = { ...valid, ...allImported, inputType, ...extra };
    expect(validateFormValues(values)).toEqual({ isValid: true });
    expect(validateFormValues({ ...values, ...missing })).toEqual({
      isValid: false,
      errorMessage: expect.stringContaining("入力データ"),
    });
  });

  test("LocalLLM でもモデル一覧が取れていれば進める", () => {
    const modelOptions = [{ value: "llama3", label: "Llama 3" }];
    expect(validateFormValues({ ...valid, provider: "local", modelOptions })).toEqual({ isValid: true });
  });
});
