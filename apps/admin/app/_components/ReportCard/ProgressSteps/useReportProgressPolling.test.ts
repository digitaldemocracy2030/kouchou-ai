import { act, renderHook, waitFor } from "@testing-library/react";
import { useReportProgressPoll } from "./useReportProgressPolling";

// Mock fetch
global.fetch = jest.fn();

// Mock timers
jest.useFakeTimers();

describe("useReportProgressPoll", () => {
  const mockFetch = fetch as jest.MockedFunction<typeof fetch>;
  const original = console.error;

  beforeAll(() => {
    console.error = jest.fn();
  });

  beforeEach(() => {
    mockFetch.mockClear();
    jest.clearAllTimers();
  });

  afterEach(() => {
    jest.runOnlyPendingTimers();
    jest.clearAllTimers();
    jest.useRealTimers();
    jest.useFakeTimers();
    jest.resetAllMocks();
  });

  afterAll(() => {
    console.error = original;
  });

  it("初期状態でloadingが設定される", () => {
    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    expect(result.current.progress).toBe("loading");
  });

  it("管理キーを付けずに admin の Route Handler を呼ぶ", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ current_step: "completed" }),
    } as Response);

    renderHook(() => useReportProgressPoll("test-slug"));

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledWith("/api/admin/reports/test-slug/status/step-json", {
        headers: {
          "Cache-Control": "no-cache, no-store, must-revalidate",
          Pragma: "no-cache",
        },
      });
    });
  });

  it("APIからcurrent_stepが返された時にprogressが更新される", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ current_step: "extraction" }),
    } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    await waitFor(() => {
      expect(result.current.progress).toBe("extraction");
    });
  });

  it("current_stepがcompletedの時にポーリングが停止される", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ current_step: "completed" }),
    } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    await waitFor(() => {
      expect(result.current.progress).toBe("completed");
    });

    // 保留中の呼び出しをクリア
    jest.runAllTimers();

    // 完了後に追加の呼び出しがないことを確認
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });

  it("completedで停止した後もrestartPollingでstep-jsonを取り直し、エラー理由を取得できる", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "completed", status: "completed" }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          current_step: "hierarchical_visualization",
          status: "error",
          error_message: "Failed to upload report artifacts to storage",
        }),
      } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    await waitFor(() => {
      expect(result.current.progress).toBe("completed");
    });

    act(() => {
      result.current.restartPolling();
    });

    await waitFor(() => {
      expect(result.current.progress).toBe("hierarchical_visualization");
      expect(result.current.isError).toBe(true);
      expect(result.current.errorMessage).toBe("Failed to upload report artifacts to storage");
    });
    expect(mockFetch).toHaveBeenCalledTimes(2);
  });

  it("current_stepがerrorの時にprogressがerrorに設定される", async () => {
    mockFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        current_step: "error",
        status: "error",
        error_message: "Step failed",
        error_log_excerpt: "trace line",
      }),
    } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    await waitFor(() => {
      expect(result.current.progress).toBe("error");
      expect(result.current.isError).toBe(true);
      expect(result.current.errorMessage).toBe("Step failed");
      expect(result.current.errorLogExcerpt).toBe("trace line");
    });
  });

  it("current_stepがloadingまたはnullの時にポーリングが継続される", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "loading" }),
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "extraction" }),
      } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    // 最初の呼び出しでloadingが返される
    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(1);
    });

    // 次のポーリングをトリガーするために時間を進める
    jest.advanceTimersByTime(3000);

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(2);
      expect(result.current.progress).toBe("extraction");
    });
  });

  it("失敗したリクエストがmaxRetriesまでリトライされる", async () => {
    mockFetch
      .mockRejectedValueOnce(new Error("Network error"))
      .mockRejectedValueOnce(new Error("Network error"))
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "extraction" }),
      } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    // 最初の失敗した試行を待つ
    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(1);
    });

    // 最初のリトライをトリガーするために時間を進める
    jest.advanceTimersByTime(5000);

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(2);
    });

    // 2回目のリトライをトリガーするために時間を進める
    jest.advanceTimersByTime(5000);

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(3);
      expect(result.current.progress).toBe("extraction");
    });
  });

  it("最大リトライ回数後にエラーが設定される", async () => {
    // maxRetriesより1多い11回の失敗した試行をモック
    for (let i = 0; i < 11; i++) {
      mockFetch.mockResolvedValueOnce({
        ok: false,
        json: async () => ({ current_step: "loading" }),
      } as Response);
    }

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    // すべてのリトライ試行を通して時間を進める
    for (let i = 0; i < 10; i++) {
      jest.advanceTimersByTime(5000);
      await waitFor(() => {});
    }

    await waitFor(() => {
      expect(result.current.progress).toBe("loading");
      expect(result.current.isError).toBe(true);
      expect(result.current.errorMessage).toBe("レポート生成状況の取得に失敗しました。");
    });
  });

  it("工程が始まった後も、成功を挟めば失敗の合計が上限を超えてもポーリングを続ける", async () => {
    // 失敗と成功を 12 回ずつ交互に返す（失敗の合計は上限の 10 回を超える）
    for (let i = 0; i < 12; i++) {
      mockFetch.mockRejectedValueOnce(new Error("Network error")).mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "extraction" }),
      } as Response);
    }
    mockFetch.mockResolvedValue({ ok: true, json: async () => ({ current_step: "completed" }) } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));
    for (let i = 0; i < 25; i++) {
      await act(async () => {
        await jest.advanceTimersByTimeAsync(5000);
      });
    }

    expect(result.current.isError).toBe(false);
    expect(result.current.progress).toBe("completed");
  });

  it("例外による最大リトライ回数後にエラーが設定される", async () => {
    // maxRetriesより1多い11回の失敗した試行をモック
    for (let i = 0; i < 11; i++) {
      mockFetch.mockRejectedValueOnce(new Error("Network error"));
    }

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    // すべてのリトライ試行を通して時間を進める
    for (let i = 0; i < 10; i++) {
      jest.advanceTimersByTime(5000);
      await waitFor(() => {});
    }

    await waitFor(() => {
      expect(result.current.progress).toBe("loading");
      expect(result.current.isError).toBe(true);
      expect(result.current.errorMessage).toBe("レポート生成状況の取得に失敗しました。");
    });
  });

  it("HTTPエラーレスポンスがリトライロジックで処理される", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
      } as Response)
      .mockResolvedValueOnce({
        ok: false,
        status: 500,
      } as Response)
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ current_step: "extraction" }),
      } as Response);

    const { result } = renderHook(() => useReportProgressPoll("test-slug"));

    // 最初の失敗した試行を待つ
    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(1);
    });

    // 最初のリトライをトリガーするために時間を進める（短い間隔）
    jest.advanceTimersByTime(2000);
    await Promise.resolve();

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(2);
    });

    // 2回目のリトライをトリガーするために時間を進める（短い間隔）
    jest.advanceTimersByTime(2000);
    await Promise.resolve();

    await waitFor(() => {
      expect(mockFetch).toHaveBeenCalledTimes(3);
      expect(result.current.progress).toBe("extraction");
    });
  });

  it("アンマウント時にクリーンアップが行われる", async () => {
    mockFetch.mockImplementation(
      () =>
        new Promise((resolve) => {
          setTimeout(() => {
            resolve({
              ok: true,
              json: async () => ({ current_step: "extraction" }),
            } as Response);
          }, 1000);
        }),
    );

    const { unmount } = renderHook(() => useReportProgressPoll("test-slug"));

    // fetchが完了する前にアンマウント
    unmount();

    // fetch完了を過ぎて時間を進める
    jest.advanceTimersByTime(5000);

    // フックがエラーなしでクリーンアップを適切に処理することを確認
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });
});
