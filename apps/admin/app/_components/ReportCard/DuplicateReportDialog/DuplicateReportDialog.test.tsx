import { system } from "@/components/theme/system";
import type { Report } from "@/type";
import { ChakraProvider } from "@chakra-ui/react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DuplicateReportDialog } from "./DuplicateReportDialog";

jest.mock("lucide-react", () => ({ ChevronRightIcon: () => null }));
jest.mock("next/navigation", () => ({ useRouter: () => ({ refresh: jest.fn() }) }));
jest.mock("./actions", () => ({ duplicateReport: jest.fn() }));
jest.mock("@/components/ui/toaster", () => ({ toaster: { create: jest.fn() } }));
const serverCatalog = require("../../../../../api/src/services/model_catalog.json");

it("複製画面も廃止済み設定を保ち、未検証と検証済みモデルを区別する", async () => {
  global.fetch = jest.fn(async (url) => {
    if (String(url).endsWith("/config"))
      return {
        ok: true,
        json: async () => ({
          config: {
            provider: "gemini",
            model: "gemini-1.5-pro",
            question: "Test",
            intro: "",
            hierarchical_clustering: { cluster_nums: [5, 50] },
          },
        }),
      } as Response;
    const provider = new URL(String(url), "http://localhost").searchParams.get("provider");
    return {
      ok: true,
      json: async () =>
        provider === "azure"
          ? [{ value: "azure-server", label: "サーバー設定を使用" }]
          : serverCatalog.filter((r: { provider: string }) => r.provider === provider),
    } as Response;
  });
  const user = userEvent.setup();
  render(
    <ChakraProvider value={system}>
      <DuplicateReportDialog report={{ slug: "example" } as Report} isOpen={true} setIsOpen={jest.fn()} />
    </ChakraProvider>,
  );
  await screen.findByRole("option", { name: "Gemini 3.8 Flash（動作未確認）" });
  const [provider, model] = screen.getAllByRole("combobox");
  const embeddingLabels = serverCatalog
    .filter((r: { kind?: string }) => r.kind === "embedding")
    .map((r: { label: string }) => r.label);
  const shownEmbeddings = () =>
    Array.from((model as HTMLSelectElement).options).filter((option) =>
      embeddingLabels.some((label: string) => option.text.startsWith(label)),
    );
  expect(embeddingLabels.length).toBeGreaterThan(0);
  expect(shownEmbeddings()).toEqual([]);
  expect(model).toHaveValue("gemini-1.5-pro");
  expect(screen.getByText(/このモデルは利用できません/)).toBeInTheDocument();
  await user.selectOptions(model, "gemini-3.8-flash");
  expect(model).toHaveValue("gemini-3.8-flash");
  await user.selectOptions(provider, "azure");
  await waitFor(() => expect(model).toBeDisabled());
  await screen.findByRole("option", { name: /^サーバー設定を使用/ });
  expect(provider).toBeEnabled();
  await user.selectOptions(provider, "openai");
  await screen.findByRole("option", { name: "GPT-5.6 Luna" });
  expect(shownEmbeddings()).toEqual([]);
  expect(model).toBeEnabled();
  await user.selectOptions(model, "gpt-5.6-luna");
  expect(model).toHaveValue("gpt-5.6-luna");
  expect(screen.getByRole("option", { name: "o3-mini（提供終了・再選択してください）" })).toBeDisabled();
});
