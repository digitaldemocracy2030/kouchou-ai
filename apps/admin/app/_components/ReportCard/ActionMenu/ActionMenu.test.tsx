import { system } from "@/components/theme/system";
import { type Report, ReportVisibility } from "@/type";
import { ChakraProvider } from "@chakra-ui/react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { reportDelete } from "../DeleteDialog/action";
import { generatePonchie } from "../PonchieDialog/generatePonchie";
import { downloadPowerPoint } from "../PowerPointDialog/downloadPowerPoint";
import { ActionMenu } from "./ActionMenu";
import { csvDownload } from "./csvDownload";
import { csvDownloadForWindows } from "./csvDownloadForWindows";
import { jsonDownload } from "./jsonDownload";

const mockRouter = { refresh: jest.fn(), push: jest.fn() };
jest.mock("next/navigation", () => ({ useRouter: () => mockRouter }));
jest.mock("lucide-react", () => new Proxy({}, { get: (_, name) => (name === "__esModule" ? true : () => null) }));
jest.mock("./csvDownload", () => ({ csvDownload: jest.fn() }));
jest.mock("./csvDownloadForWindows", () => ({ csvDownloadForWindows: jest.fn() }));
jest.mock("./jsonDownload", () => ({ jsonDownload: jest.fn() }));
jest.mock("../DeleteDialog/action", () => ({ reportDelete: jest.fn() }));
jest.mock("../PonchieDialog/generatePonchie", () => ({ generatePonchie: jest.fn() }));
jest.mock("../PowerPointDialog/downloadPowerPoint", () => ({ downloadPowerPoint: jest.fn() }));

const mockToast = { create: jest.fn(), promise: jest.fn() };
jest.mock("@/components/ui/toaster", () => ({
  toaster: {
    create: (...args: unknown[]) => mockToast.create(...args),
    promise: (...args: unknown[]) => mockToast.promise(...args),
  },
}));

// jsdom には ResizeObserver がなく、メニューや選択欄を開くと例外になる
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

const ready: Report = {
  slug: "demo",
  status: "ready",
  title: "テストレポート",
  description: "",
  isPubcom: true,
  visibility: ReportVisibility.PUBLIC,
  analysis: { commentNum: 1, argumentsNum: 1, clusterNum: 1 },
};
const openers = { edit: jest.fn(), cluster: jest.fn(), visualization: jest.fn() };

async function openMenu(report: Report = ready) {
  const user = userEvent.setup();
  render(
    <ChakraProvider value={system}>
      <ActionMenu
        report={report}
        setIsEditDialogOpen={openers.edit}
        setIsClusterEditDialogOpen={openers.cluster}
        setIsVisualizationConfigDialogOpen={openers.visualization}
      />
    </ChakraProvider>,
  );
  await user.click(screen.getByRole("button", { name: "report-actions" }));
  await screen.findByRole("menuitem", { name: "削除" });
  return user;
}

// ブラウザに渡したファイル（名前・種類・中身）を記録する
const saved: { name: string; type: string; blob: Blob }[] = [];
const originalFetch = global.fetch;
const { createObjectURL, revokeObjectURL } = URL;
let latestBlob: Blob;

beforeEach(() => {
  jest.clearAllMocks();
  mockToast.promise.mockImplementation((promise: Promise<unknown>) => promise.catch(() => {}));
  saved.length = 0;
  URL.createObjectURL = jest.fn((blob) => {
    latestBlob = blob as Blob;
    return "blob:test";
  });
  URL.revokeObjectURL = jest.fn();
  jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.href).toBe("blob:test");
    saved.push({ name: this.download, type: latestBlob.type, blob: latestBlob });
  });
});
afterEach(() => {
  jest.mocked(HTMLAnchorElement.prototype.click).mockRestore();
  Object.assign(URL, { createObjectURL, revokeObjectURL });
  global.fetch = originalFetch;
});

function readBytes(blob: Blob) {
  return new Promise<number[]>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve([...new Uint8Array(reader.result as ArrayBuffer)]);
    reader.readAsArrayBuffer(blob);
  });
}

// UTF-8 の「あ」。文字列として扱うと壊れる
const bytes = [0xef, 0xbb, 0xbf, 0xe3, 0x81, 0x82];
const data = Buffer.from(bytes).toString("base64");

describe("状態によって選べる操作", () => {
  const readyOnly = [
    "意見グループ編集",
    "可視化設定",
    "ポンチ絵を作る",
    "CSVダウンロード",
    "JSONダウンロード",
    "PowerPoint 書き出し",
  ];

  it.each([
    ["ready", ["再利用", ...readyOnly], []],
    ["error", ["再利用"], readyOnly],
    ["processing", [], ["再利用", ...readyOnly]],
  ])("%s のレポート", async (status, shown, hidden) => {
    await openMenu({ ...ready, status } as Report);
    const names = screen.getAllByRole("menuitem").map((item) => item.textContent);
    expect(names).toEqual(expect.arrayContaining(shown));
    for (const name of hidden) expect(names).not.toContain(name);
  });

  it("元コメントを公開しない設定のレポートには、CSV を出さない", async () => {
    await openMenu({ ...ready, isPubcom: false });
    expect(screen.queryByRole("menuitem", { name: /CSV/ })).not.toBeInTheDocument();
  });

  it.each([
    ["レポート名編集", openers.edit],
    ["意見グループ編集", openers.cluster],
    ["可視化設定", openers.visualization],
  ])("「%s」は対応するダイアログだけを開く", async (name, opener) => {
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name }));
    expect(opener).toHaveBeenCalledWith(true);
    for (const other of Object.values(openers)) if (other !== opener) expect(other).not.toHaveBeenCalled();
  });

  it("「再利用」はこのレポートの再利用画面へ進む", async () => {
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "再利用" }));
    expect(mockRouter.push).toHaveBeenCalledWith("/reuse/demo");
  });
});

describe("データのダウンロード", () => {
  const downloads = [
    { name: "JSONダウンロード", action: jsonDownload, inCsvMenu: false },
    { name: "CSVダウンロード", action: csvDownload, inCsvMenu: true },
    { name: "CSV for Excelダウンロード", action: csvDownloadForWindows, inCsvMenu: true },
  ];

  async function choose({ name, inCsvMenu }: (typeof downloads)[number]) {
    const user = await openMenu();
    if (inCsvMenu) {
      await user.click(screen.getByRole("menuitem", { name: "CSVダウンロード" }));
      await screen.findByRole("menuitem", { name: "CSV for Excelダウンロード" });
    }
    // CSV はサブメニューの見出しと項目が同じ名前なので、後に出る項目を選ぶ
    await user.click(screen.getAllByRole("menuitem", { name }).slice(-1)[0]);
  }

  it.each(downloads)("$name は、受け取った中身をバイト単位でそのまま保存する", async (download) => {
    jest
      .mocked(download.action)
      .mockResolvedValue({ success: true, data, filename: "report.dat", contentType: "text/x-test" });
    await choose(download);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({ name: "report.dat", type: "text/x-test" });
    expect(await readBytes(saved[0].blob)).toEqual(bytes);
    expect(download.action).toHaveBeenCalledWith("demo");
    for (const other of downloads) if (other !== download) expect(other.action).not.toHaveBeenCalled();
  });

  it.each(downloads)("$name に失敗したら、ファイルを保存せず理由を知らせる", async (download) => {
    jest.mocked(download.action).mockResolvedValue({ success: false, error: "取得できない理由" });
    await choose(download);
    await waitFor(() =>
      expect(mockToast.create).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error", description: "取得できない理由" }),
      ),
    );
    expect(saved).toEqual([]);
  });
});

describe("HTML 書き出し", () => {
  const respond = (init: { ok: boolean; disposition?: string }) =>
    ({
      ok: init.ok,
      headers: new Headers(init.disposition ? { "Content-Disposition": init.disposition } : {}),
      blob: async () => new Blob(["zip"], { type: "application/zip" }),
    }) as Response;

  it.each([
    ["attachment; filename=kouchou-ai-2026.zip", "kouchou-ai-2026.zip"],
    [undefined, "kouchou-ai.zip"],
  ])("選んだレポートだけを書き出し、ZIP を保存する（%s）", async (disposition, name) => {
    const fetchMock = jest.fn().mockResolvedValue(respond({ ok: true, disposition }));
    global.fetch = fetchMock;
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "HTML書き出し" }));
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toMatchObject({ name, type: "application/zip" });
    const [url, init] = fetchMock.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/download", "POST", { slugs: "demo" }]);
  });

  it("ビルドに失敗したら、エラーの本文を ZIP として保存せず失敗を知らせる", async () => {
    global.fetch = jest.fn().mockResolvedValue(respond({ ok: false }));
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "HTML書き出し" }));
    await act(async () => {
      await expect(mockToast.promise.mock.calls[0][0]).rejects.toThrow("ビルドに失敗しました");
    });
    expect(saved).toEqual([]);
  });

  it.each([ReportVisibility.UNLISTED, ReportVisibility.PRIVATE])("%s のレポートは書き出せない", async (visibility) => {
    global.fetch = jest.fn();
    await openMenu({ ...ready, visibility });
    const item = screen.getByRole("menuitem", { name: "HTML書き出し" });
    expect(item).toHaveAttribute("aria-disabled", "true");
    act(() => item.click());
    expect(global.fetch).not.toHaveBeenCalled();
    expect(mockToast.promise).not.toHaveBeenCalled();
  });
});

describe("削除", () => {
  async function openDelete() {
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "削除" }));
    expect(await screen.findByText("テストレポート")).toBeInTheDocument();
    expect(reportDelete).not.toHaveBeenCalled();
    return user;
  }

  it("確認してから、選んだレポートを削除して一覧を取り直す", async () => {
    jest.mocked(reportDelete).mockResolvedValue({ success: true });
    const user = await openDelete();
    await user.click(screen.getByRole("button", { name: "削除する" }));
    await waitFor(() => expect(mockRouter.refresh).toHaveBeenCalledTimes(1));
    expect(reportDelete).toHaveBeenCalledWith("demo");
    await waitFor(() => expect(screen.queryByRole("button", { name: "削除する" })).not.toBeInTheDocument());
  });

  it("キャンセルすれば削除しない", async () => {
    const user = await openDelete();
    await user.click(screen.getByRole("button", { name: "キャンセル" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "削除する" })).not.toBeInTheDocument());
    expect(reportDelete).not.toHaveBeenCalled();
  });

  it("失敗したら理由を知らせ、確認画面を残す", async () => {
    jest.mocked(reportDelete).mockResolvedValue({ success: false, error: "削除できない理由" });
    const user = await openDelete();
    await user.click(screen.getByRole("button", { name: "削除する" }));
    await waitFor(() =>
      expect(mockToast.create).toHaveBeenCalledWith(
        expect.objectContaining({ type: "error", description: "削除できない理由" }),
      ),
    );
    expect(mockRouter.refresh).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "削除する" })).toBeInTheDocument();
  });
});

describe("PowerPoint 書き出し", () => {
  async function openPowerPoint(visibility = ReportVisibility.PUBLIC) {
    const user = await openMenu({ ...ready, visibility });
    await user.click(screen.getByRole("menuitem", { name: "PowerPoint 書き出し" }));
    return { user, button: await screen.findByRole("button", { name: "ダウンロード" }) };
  }

  it.each([
    [ReportVisibility.PUBLIC, true],
    [ReportVisibility.UNLISTED, false],
    [ReportVisibility.PRIVATE, false],
  ])("%s のレポートでは、元レポートへのリンクを入れるか: %p", async (visibility, includeLink) => {
    jest
      .mocked(downloadPowerPoint)
      .mockResolvedValue({ ok: true, data, filename: "deck.pptx", contentType: "application/x-test" } as never);
    const { user, button } = await openPowerPoint(visibility);
    await user.click(button);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(downloadPowerPoint).toHaveBeenCalledWith("demo", includeLink, undefined);
    expect(saved[0].name).toBe("deck.pptx");
    await waitFor(() => expect(screen.queryByRole("button", { name: "ダウンロード" })).not.toBeInTheDocument());
  });

  it("失敗したら画面を閉じずに理由を示し、もう一度試せる", async () => {
    jest.mocked(downloadPowerPoint).mockResolvedValue({ ok: false, error: "表紙画像を読み込めませんでした。" });
    const { user, button } = await openPowerPoint();
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("表紙画像を読み込めませんでした。");
    expect(saved).toEqual([]);
    expect(button).toBeEnabled();
  });

  it.each([
    ["8 MB を超える画像", "image/png", 8 * 1024 * 1024 + 1],
    ["PNG・JPEG 以外の画像", "image/gif", 10],
  ])("%sは、送る前に断る", async (_name, type, size) => {
    const { button } = await openPowerPoint();
    const file = new File(["x"], "cover", { type });
    Object.defineProperty(file, "size", { value: size });
    // 「すべてのファイル」から選ぶと accept は効かない
    const user = userEvent.setup({ applyAccept: false });
    await user.upload(screen.getByLabelText(/表紙画像/), file);
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("8 MB 以下の PNG または JPEG");
    expect(downloadPowerPoint).not.toHaveBeenCalled();
  });
});

describe("PowerPoint の表紙画像", () => {
  const originalImage = global.Image;
  afterEach(() => {
    global.Image = originalImage;
  });

  /** jsdom は画像を読まないので、読めた・壊れていたときのブラウザの知らせを模す */
  async function downloadWithCover(readable: boolean) {
    global.Image = class {
      naturalWidth = 640;
      naturalHeight = 480;
      onload = () => {};
      onerror = () => {};
      set src(_: string) {
        setTimeout(() => (readable ? this.onload() : this.onerror()));
      }
    } as unknown as typeof Image;
    jest
      .mocked(downloadPowerPoint)
      .mockResolvedValue({ ok: true, data, filename: "deck.pptx", contentType: "application/x-test" } as never);
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "PowerPoint 書き出し" }));
    const file = new File([new Uint8Array(bytes)], "cover.png", { type: "image/png" });
    await user.upload(await screen.findByLabelText(/表紙画像/), file);
    await user.click(screen.getByRole("button", { name: "ダウンロード" }));
  }

  it("選んだ画像の中身と大きさを渡す", async () => {
    await downloadWithCover(true);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(downloadPowerPoint).toHaveBeenCalledWith("demo", true, {
      data: `data:image/png;base64,${data}`,
      width: 640,
      height: 480,
    });
  });

  it("壊れた画像なら、表紙なしで黙って書き出さずに知らせる", async () => {
    await downloadWithCover(false);
    expect(await screen.findByRole("alert")).toHaveTextContent("表紙画像を読み込めませんでした。");
    expect(downloadPowerPoint).not.toHaveBeenCalled();
  });
});

describe("ポンチ絵", () => {
  async function openPonchie() {
    const user = await openMenu();
    await user.click(screen.getByRole("menuitem", { name: "ポンチ絵を作る" }));
    const button = await screen.findByRole("button", { name: "生成" });
    // 料金がかかるので、開いただけでは生成しない
    expect(generatePonchie).not.toHaveBeenCalled();
    return { user, button };
  }

  it("生成を押したときだけ生成し、表示した画像を保存できる", async () => {
    jest.mocked(generatePonchie).mockResolvedValue({ ok: true, data });
    const { user, button } = await openPonchie();
    await user.click(button);
    expect(await screen.findByRole("img", { name: "生成した論点の概念図" })).toHaveAttribute(
      "src",
      `data:image/png;base64,${data}`,
    );
    expect(generatePonchie).toHaveBeenCalledTimes(1);
    expect(generatePonchie).toHaveBeenCalledWith("demo");
    await user.click(screen.getByRole("button", { name: "PNG をダウンロード" }));
    expect(saved[0]).toMatchObject({ name: "kouchou_demo_ponchie.png", type: "image/png" });
    expect(await readBytes(saved[0].blob)).toEqual(bytes);
  });

  it("生成の途中で閉じて、料金のかかった画像を失うことがない", async () => {
    let finish = (_: Awaited<ReturnType<typeof generatePonchie>>) => {};
    jest.mocked(generatePonchie).mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    const { user, button } = await openPonchie();
    await user.click(button);
    expect(await screen.findByText("生成しています…")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await act(async () => finish({ ok: true, data }));
    expect(await screen.findByRole("img", { name: "生成した論点の概念図" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByText("ポンチ絵を作る", { selector: "h2" })).not.toBeInTheDocument());
  });

  it("失敗したら理由を示し、やり直して成功すれば理由を消す", async () => {
    jest
      .mocked(generatePonchie)
      .mockResolvedValueOnce({ ok: false, error: "利用上限です" })
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValueOnce({ ok: true, data });
    const { user, button } = await openPonchie();
    await user.click(button);
    expect(await screen.findByText("利用上限です")).toBeInTheDocument();
    await user.click(button);
    expect(await screen.findByText("ポンチ絵を生成できませんでした。")).toBeInTheDocument();
    await user.click(button);
    expect(await screen.findByRole("button", { name: "PNG をダウンロード" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
