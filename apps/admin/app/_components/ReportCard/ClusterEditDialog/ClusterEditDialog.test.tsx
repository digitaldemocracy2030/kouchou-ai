import type { ClusterResponse, Report } from "@/type";
import { ReportVisibility } from "@/type";
import { ChakraProvider, createSystem, defaultConfig } from "@chakra-ui/react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { ClusterEditDialog } from "./ClusterEditDialog";

// Mock the toaster
jest.mock("@/components/ui/toaster", () => ({
  toaster: {
    create: jest.fn(),
  },
}));

// Mock the server actions
jest.mock("./actions", () => ({
  fetchClusters: jest.fn(),
  updateCluster: jest.fn(),
}));

// Mock the API utility
jest.mock("@/app/utils/api", () => ({
  getApiBaseUrl: jest.fn(() => "http://localhost:8000"),
}));

// Mock environment variables
process.env.NEXT_PUBLIC_ADMIN_API_KEY = "test-api-key";

const mockReport: Report = {
  slug: "test-report",
  status: "processing",
  title: "Test Report",
  description: "Test Description",
  isPubcom: false,
  visibility: ReportVisibility.PUBLIC,
};

const mockClusters: ClusterResponse[] = [
  {
    level: 1,
    id: "cluster-1",
    label: "Test Cluster 1",
    description: "Description for cluster 1",
    value: 10,
    parent: null,
    density: 0.8,
    density_rank: 1,
    density_rank_percentile: 90,
  },
  {
    level: 1,
    id: "cluster-2",
    label: "Test Cluster 2",
    description: "Description for cluster 2",
    value: 5,
    parent: null,
    density: 0.6,
    density_rank: 2,
    density_rank_percentile: 70,
  },
  {
    level: 2,
    id: "cluster-3",
    label: "Test Cluster 3",
    description: "Description for cluster 3",
    value: 3,
    parent: "cluster-1",
    density: 0.4,
    density_rank: 3,
    density_rank_percentile: 50,
  },
];

// jsdom には ResizeObserver と scrollTo がなく、選択欄を開くと例外になる
Element.prototype.scrollTo = () => {};
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;

const system = createSystem(defaultConfig);

const TestWrapper = ({ children }: { children: React.ReactNode }) => (
  <ChakraProvider value={system}>{children}</ChakraProvider>
);

describe("ClusterEditDialog", () => {
  const mockOnClose = jest.fn();
  const mockFetchClusters = require("./actions").fetchClusters;
  const mockUpdateCluster = require("./actions").updateCluster;

  beforeEach(() => {
    jest.clearAllMocks();
    mockFetchClusters.mockResolvedValue({
      success: true,
      clusters: mockClusters,
    });
    mockUpdateCluster.mockResolvedValue({
      success: true,
    });
  });

  it("ダイアログが開いているときにレンダリングされる", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(screen.getByText("意見グループを編集")).toBeInTheDocument();
    });
  });

  it("ダイアログが閉じているときはレンダリングされない", () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={false} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    expect(screen.queryByText("意見グループを編集")).not.toBeInTheDocument();
  });

  it("ダイアログが開かれたときにクラスタ一覧を取得する", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(mockFetchClusters).toHaveBeenCalledWith("test-report");
    });
  });

  it("利用可能な階層レベルが表示される", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue("第1階層")).toBeInTheDocument();
    });
  });

  it("選択された階層のクラスタが表示される", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText("タイトルを入力");
      expect(titleInput).toHaveValue("Test Cluster 1");
    });
  });

  it("クラスタが選択されたときにフォームフィールドが更新される", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText("タイトルを入力");
      const descriptionTextarea = screen.getByPlaceholderText("説明を入力");
      expect(titleInput).toHaveValue("Test Cluster 1");
      expect(descriptionTextarea).toHaveValue("Description for cluster 1");
    });
  });

  it("クラスタのタイトルと説明を編集できる", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    const user = userEvent.setup();

    const titleInput = await screen.findByPlaceholderText("タイトルを入力");
    const descriptionTextarea = await screen.findByPlaceholderText("説明を入力");

    await user.clear(titleInput);
    await user.type(titleInput, "Updated Title");
    await user.clear(descriptionTextarea);
    await user.type(descriptionTextarea, "Updated Description");

    expect(titleInput).toHaveValue("Updated Title");
    expect(descriptionTextarea).toHaveValue("Updated Description");
  });

  it("保存ボタンがクリックされたときに変更が送信される", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    const user = userEvent.setup();

    const titleInput = await screen.findByPlaceholderText("タイトルを入力");
    await user.clear(titleInput);
    await user.type(titleInput, "Updated Title");

    const saveButton = screen.getByText("保存");
    await user.click(saveButton);

    await waitFor(() => {
      expect(mockUpdateCluster).toHaveBeenCalledWith("test-report", expect.any(FormData));
    });

    // Verify FormData contents
    const formDataCall = mockUpdateCluster.mock.calls[0][1] as FormData;
    expect(formDataCall.get("id")).toBe("cluster-1");
    expect(formDataCall.get("label")).toBe("Updated Title");
    expect(formDataCall.get("description")).toBe("Description for cluster 1");
  });

  describe("編集対象の切り替え", () => {
    /** 選択欄（0: 階層、1: 意見グループ）を開いて選ぶ */
    async function pick(user: ReturnType<typeof userEvent.setup>, index: number, name: string) {
      await user.click(screen.getAllByRole("combobox").filter((element) => element.tagName === "BUTTON")[index]);
      await user.click(await screen.findByRole("option", { name }));
    }

    async function open(clusters: ClusterResponse[]) {
      mockFetchClusters.mockResolvedValue({ success: true, clusters });
      const user = userEvent.setup();
      render(
        <TestWrapper>
          <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
        </TestWrapper>,
      );
      await screen.findByPlaceholderText("タイトルを入力");
      return user;
    }

    async function save(user: ReturnType<typeof userEvent.setup>) {
      await user.click(screen.getByText("保存"));
      await waitFor(() => expect(mockUpdateCluster).toHaveBeenCalledTimes(1));
      return Object.fromEntries(mockUpdateCluster.mock.calls[0][1] as FormData);
    }

    it("選び直した意見グループの ID と、そのタイトル・説明をそろえて送る", async () => {
      const user = await open(mockClusters);
      await pick(user, 1, "Test Cluster 2");
      await waitFor(() => expect(screen.getByPlaceholderText("タイトルを入力")).toHaveValue("Test Cluster 2"));
      await user.type(screen.getByPlaceholderText("説明を入力"), "（追記）");
      expect(await save(user)).toEqual({
        id: "cluster-2",
        label: "Test Cluster 2",
        description: "Description for cluster 2（追記）",
      });
      await waitFor(() => expect(mockOnClose).toHaveBeenCalledWith(false));
    });

    it("階層を変えると、その階層の意見グループだけから選んで編集できる", async () => {
      const lower = { ...mockClusters[2], id: "cluster-4", label: "Test Cluster 4", description: "D4", value: 1 };
      const user = await open([...mockClusters, lower]);
      await pick(user, 0, "第2階層");
      await waitFor(() => expect(screen.getByPlaceholderText("タイトルを入力")).toHaveValue("Test Cluster 3"));
      await user.click(screen.getAllByRole("combobox").filter((element) => element.tagName === "BUTTON")[1]);
      const lowerOption = await screen.findByRole("option", { name: "Test Cluster 4" });
      expect(screen.queryByRole("option", { name: "Test Cluster 1" })).not.toBeInTheDocument();
      await user.click(lowerOption);
      await waitFor(() => expect(screen.getByPlaceholderText("タイトルを入力")).toHaveValue("Test Cluster 4"));
      expect(await save(user)).toEqual({ id: "cluster-4", label: "Test Cluster 4", description: "D4" });
    });

    it("階層を変えてすぐ保存しても、選択欄に出ているグループの内容を送る（一覧の並びが件数順でない場合）", async () => {
      const small = { ...mockClusters[2], id: "cluster-4", label: "Test Cluster 4", description: "D4", value: 1 };
      const user = await open([mockClusters[0], small, mockClusters[2]]);
      await pick(user, 0, "第2階層");
      await waitFor(() => expect(screen.getByPlaceholderText("タイトルを入力")).toHaveValue("Test Cluster 3"));
      expect(await save(user)).toEqual({
        id: "cluster-3",
        label: "Test Cluster 3",
        description: mockClusters[2].description,
      });
    });

    it("第2階層に同じ件数のグループがあっても、最初は第1階層のグループの内容を出す", async () => {
      const user = await open([{ ...mockClusters[2], value: mockClusters[0].value }, mockClusters[0]]);
      expect(await save(user)).toMatchObject({ id: "cluster-1", label: "Test Cluster 1" });
    });

    it("一覧の並びが件数順でなくても、最初に表示した内容と送る ID がずれない", async () => {
      const user = await open([mockClusters[1], mockClusters[0], mockClusters[2]]);
      expect(screen.getByPlaceholderText("タイトルを入力")).toHaveValue("Test Cluster 1");
      expect(await save(user)).toMatchObject({ id: "cluster-1", label: "Test Cluster 1" });
    });
  });

  it("キャンセルボタンがクリックされたときにダイアログが閉じる", async () => {
    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    const user = userEvent.setup();

    await waitFor(() => {
      expect(screen.getByText("キャンセル")).toBeInTheDocument();
    });

    const cancelButton = screen.getByText("キャンセル");
    await user.click(cancelButton);

    expect(mockOnClose).toHaveBeenCalled();
  });

  it("クラスタが存在しないときはダイアログが表示されない", async () => {
    mockFetchClusters.mockResolvedValue({
      success: true,
      clusters: [],
    });

    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(screen.queryByText("意見グループを編集")).not.toBeInTheDocument();
    });
  });

  it("クラスタ取得時のAPIエラーを処理する", async () => {
    const mockToaster = require("@/components/ui/toaster").toaster;
    mockFetchClusters.mockResolvedValue({
      success: false,
      error: "クラスタ一覧の取得に失敗しました",
    });

    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(mockToaster.create).toHaveBeenCalledWith({
        type: "error",
        title: "エラー",
        description: "意見グループ一覧の取得に失敗しました。",
      });
    });
  });

  it("クラスタ更新時のAPIエラーを処理する", async () => {
    const mockToaster = require("@/components/ui/toaster").toaster;
    mockUpdateCluster.mockResolvedValue({
      success: false,
      error: "入力データが不正です: Invalid data",
    });

    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    const user = userEvent.setup();

    const saveButton = await screen.findByText("保存");
    await user.click(saveButton);

    await waitFor(() => {
      expect(mockToaster.create).toHaveBeenCalledWith({
        type: "error",
        title: "更新エラー",
        description: "入力データが不正です: Invalid data",
      });
    });
    // 入力した内容を失わないよう、失敗したら閉じない
    expect(mockOnClose).not.toHaveBeenCalled();
  });

  it("クラスタが選択されている場合のみ編集フォームが表示される", async () => {
    mockFetchClusters.mockResolvedValue({
      success: true,
      clusters: [],
    });

    render(
      <TestWrapper>
        <ClusterEditDialog report={mockReport} isOpen={true} setIsClusterEditDialogOpen={mockOnClose} />
      </TestWrapper>,
    );

    await waitFor(() => {
      expect(screen.queryByText("意見グループの編集")).not.toBeInTheDocument();
    });
  });

  describe("取得に失敗・0 件だった後の再オープン", () => {
    // ActionMenu と同じく、開くときは setOpen(true) を呼ぶだけの親を模す
    function Harness() {
      const [isOpen, setIsOpen] = useState(false);
      return (
        <TestWrapper>
          <button type="button" onClick={() => setIsOpen(true)}>
            意見グループ編集
          </button>
          <ClusterEditDialog report={mockReport} isOpen={isOpen} setIsClusterEditDialogOpen={setIsOpen} />
        </TestWrapper>
      );
    }

    it("取得に失敗した後にもう一度押すと再取得してダイアログが開く", async () => {
      mockFetchClusters
        .mockResolvedValueOnce({ success: false, error: "failed" })
        .mockResolvedValue({ success: true, clusters: mockClusters });
      const user = userEvent.setup();
      render(<Harness />);

      await user.click(screen.getByText("意見グループ編集"));
      await waitFor(() => expect(mockFetchClusters).toHaveBeenCalledTimes(1));
      await waitFor(() =>
        expect(require("@/components/ui/toaster").toaster.create).toHaveBeenCalledWith(
          expect.objectContaining({ type: "error" }),
        ),
      );

      await user.click(screen.getByText("意見グループ編集"));
      await waitFor(() => expect(mockFetchClusters).toHaveBeenCalledTimes(2));
      expect(await screen.findByText("意見グループを編集")).toBeInTheDocument();
    });

    it("0 件だったときは理由を示し、もう一度押すと再取得してダイアログが開く", async () => {
      const mockToaster = require("@/components/ui/toaster").toaster;
      mockFetchClusters
        .mockResolvedValueOnce({ success: true, clusters: [] })
        .mockResolvedValue({ success: true, clusters: mockClusters });
      const user = userEvent.setup();
      render(<Harness />);

      await user.click(screen.getByText("意見グループ編集"));
      await waitFor(() =>
        expect(mockToaster.create).toHaveBeenCalledWith({
          type: "info",
          title: "お知らせ",
          description: "編集できる意見グループがありません。",
        }),
      );

      await user.click(screen.getByText("意見グループ編集"));
      await waitFor(() => expect(mockFetchClusters).toHaveBeenCalledTimes(2));
      expect(await screen.findByText("意見グループを編集")).toBeInTheDocument();
    });
  });
});
