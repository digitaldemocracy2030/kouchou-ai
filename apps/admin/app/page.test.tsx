import { system } from "@/components/theme/system";
import { type Report, ReportVisibility } from "@/type";
import { ChakraProvider } from "@chakra-ui/react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Page from "./page";

// 一覧の表示と公開状態の切り替えを、api への要求まで含めて確かめる
const mockRouter = { refresh: jest.fn(), push: jest.fn() };
jest.mock("next/navigation", () => ({ useRouter: () => mockRouter }));
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));
const mockToast = jest.fn();
jest.mock("@/components/ui/toaster", () => ({
  toaster: {
    create: (toast: unknown) => mockToast(toast),
    promise: (promise: Promise<unknown>) => promise.catch(() => {}),
  },
}));

// jsdom には ResizeObserver がなく、メニューや選択欄を開くと例外になる
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

const originalEnv = process.env;
const originalFetch = global.fetch;
const mockFetch = jest.fn();
const respond = (body: unknown, status = 200) =>
  ({ ok: status >= 200 && status < 300, status, json: async () => body }) as Response;

const report = (slug: string, visibility: ReportVisibility, analysis = [10, 20, 3]): Report => ({
  slug,
  visibility,
  status: "ready",
  title: `${slug} の題名`,
  description: "",
  isPubcom: false,
  createdAt: "2026-10-19T00:00:00+00:00",
  analysis: { commentNum: analysis[0], argumentsNum: analysis[1], clusterNum: analysis[2] },
});

async function open() {
  render(<ChakraProvider value={system}>{await Page()}</ChakraProvider>);
}

beforeEach(() => {
  jest.clearAllMocks();
  mockFetch.mockReset();
  global.fetch = mockFetch;
  process.env = {
    ...originalEnv,
    NEXT_PUBLIC_API_BASEPATH: "http://api.test",
    ADMIN_API_KEY: "admin-key",
    NEXT_PUBLIC_CLIENT_BASEPATH: "http://viewer.test",
  };
});
afterEach(() => {
  process.env = originalEnv;
  global.fetch = originalFetch;
});

it("管理キーを付けて最新の一覧を取り、レポートごとの件数と公開ビューアへのリンクを出す", async () => {
  mockFetch.mockResolvedValue(
    respond([
      report("first", ReportVisibility.PUBLIC, [111, 222, 33]),
      report("second", ReportVisibility.PRIVATE, [999999, 2500000, 0]),
    ]),
  );
  await open();

  expect(mockFetch).toHaveBeenCalledWith(
    "http://api.test/admin/reports",
    expect.objectContaining({ cache: "no-store", headers: expect.objectContaining({ "x-api-key": "admin-key" }) }),
  );
  for (const text of ["first の題名", "second の題名", "111", "222", "33", "999999", "2M"]) {
    expect(screen.getByText(text)).toBeInTheDocument();
  }
  const links = screen.getAllByRole("link").map((link) => link.getAttribute("href"));
  expect(links).toEqual(expect.arrayContaining(["http://viewer.test/first", "http://viewer.test/second", "/create"]));
});

it("0 件のときは、エラーではなく作成への入口を出す", async () => {
  mockFetch.mockResolvedValue(respond([]));
  await open();
  expect(screen.getByText("レポートが0件です")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /新規作成/ })).toHaveAttribute("href", "/create");
  expect(screen.queryByRole("button", { name: "全レポートをエクスポート" })).not.toBeInTheDocument();
});

it("全レポートの書き出しは、レポートを絞らずに頼み、終わるまで二重に押せない", async () => {
  mockFetch.mockResolvedValueOnce(respond([report("demo", ReportVisibility.PUBLIC)]));
  let finish = (_: Response) => {};
  mockFetch.mockReturnValueOnce(
    new Promise<Response>((resolve) => {
      finish = resolve;
    }),
  );
  await open();
  await userEvent.setup().click(screen.getByRole("button", { name: "全レポートをエクスポート" }));
  const [url, init] = mockFetch.mock.calls[1];
  expect([url, JSON.parse(init.body)]).toEqual(["/api/download", { slugs: "" }]);
  expect(screen.getByRole("button", { name: /エクスポート中/ })).toBeDisabled();

  finish(respond({ message: "Build failed" }, 500));
  await waitFor(() => expect(screen.getByRole("button", { name: "全レポートをエクスポート" })).toBeEnabled());
});

describe("一覧を取得できないとき", () => {
  beforeEach(() => {
    jest.spyOn(console, "error").mockImplementation(() => {});
  });
  afterEach(() => {
    jest.mocked(console.error).mockRestore();
  });

  it.each([
    [401, /ADMIN_API_KEY/],
    [403, /アクセス権限/],
    [404, /http:\/\/api\.test\/admin\/reports/],
    [500, /内部エラー/],
    [502, /内部エラー/],
    [503, /内部エラー/],
    [418, /418/],
  ])("%i は 0 件と見せず、対処の手がかりを示す", async (status, clue) => {
    mockFetch.mockResolvedValue(respond([], status));
    await open();
    expect(screen.getByText(clue)).toBeInTheDocument();
    expect(screen.queryByText("レポートが0件です")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("admin-key");
  });

  it("API が一覧を読めていない（503 と理由）ときは、内部エラーでなくその理由を示す", async () => {
    mockFetch.mockResolvedValue(respond({ detail: "一覧を読めていない理由" }, 503));
    await open();
    expect(screen.getByText("レポート一覧を表示できません")).toBeInTheDocument();
    expect(screen.getByText("一覧を読めていない理由")).toBeInTheDocument();
    expect(screen.queryByText("レポートが0件です")).not.toBeInTheDocument();
  });

  it("API の手前のサーバーが返す、JSON でない 503 でも画面を出す", async () => {
    const json = async () => {
      throw new SyntaxError("not JSON");
    };
    mockFetch.mockResolvedValue({ ...respond(null, 503), json });
    await open();
    expect(screen.getByText(/内部エラー/)).toBeInTheDocument();
  });

  it.each(["fetch failed", "connect ECONNREFUSED 127.0.0.1:8000"])(
    "接続できない（%s）なら接続先を示す",
    async (message) => {
      mockFetch.mockRejectedValue(new TypeError(message));
      await open();
      expect(screen.getByText("APIサーバーに接続できません")).toBeInTheDocument();
      expect(screen.getByText(/http:\/\/api\.test\/admin\/reports/)).toBeInTheDocument();
    },
  );

  it("その他の失敗は、接続の問題と取り違えずに原因を示す", async () => {
    mockFetch.mockRejectedValue(new TypeError("Invalid URL"));
    await open();
    expect(screen.getByText("Invalid URL")).toBeInTheDocument();
    expect(screen.queryByText("APIサーバーに接続できません")).not.toBeInTheDocument();
  });
});

describe("公開状態の切り替え", () => {
  /** 一覧を開き、公開設定のメニューから選ぶ。以後の要求には response を返す */
  async function choose(current: ReportVisibility, label: string, response: Response) {
    mockFetch.mockResolvedValueOnce(respond([report("demo", current)])).mockResolvedValue(response);
    await open();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "公開設定を変更" }));
    const menu = await screen.findByRole("menu");
    await user.click(within(menu).getByRole("menuitem", { name: label }));
  }

  it.each([
    [ReportVisibility.PRIVATE, "公開", "public"],
    [ReportVisibility.PUBLIC, "限定公開", "unlisted"],
    [ReportVisibility.PUBLIC, "非公開", "private"],
  ])("%s から「%s」を選ぶと、その状態を保存して一覧を取り直す", async (current, label, visibility) => {
    await choose(current, label, respond({ visibility }));
    await waitFor(() => expect(mockRouter.refresh).toHaveBeenCalledTimes(1));
    expect(mockFetch).toHaveBeenCalledTimes(2);
    const [url, init] = mockFetch.mock.calls[1];
    expect(url).toBe("http://api.test/admin/reports/demo/visibility");
    expect(JSON.parse(init.body)).toEqual({ visibility });
    expect(mockToast).not.toHaveBeenCalled();
  });

  it("保存に失敗したら理由を知らせ、変わったように見せない", async () => {
    const consoleError = jest.spyOn(console, "error").mockImplementation(() => {});
    await choose(ReportVisibility.PUBLIC, "非公開", respond({ detail: "保存できない理由" }, 500));
    await waitFor(() =>
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error", description: "保存できない理由" }),
      ),
    );
    expect(mockRouter.refresh).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it("今と同じ状態を選んでも、api を呼ばない", async () => {
    await choose(ReportVisibility.PUBLIC, "公開", respond({}));
    await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
    expect(mockFetch).toHaveBeenCalledTimes(1);
  });
});
