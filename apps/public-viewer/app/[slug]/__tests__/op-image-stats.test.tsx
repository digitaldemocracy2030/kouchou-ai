/**
 * @jest-environment node
 */
import type { Result } from "@/type";
import { ImageResponse } from "next/og";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { OpImage } from "../_op-image";

jest.mock("next/og", () => ({ ImageResponse: jest.fn() }));

const legacyResult = {
  arguments: [{ arg_id: "A1_0", argument: "意見", comment_id: "1", x: 0, y: 0, p: 0, cluster_ids: ["0", "1"] }],
  clusters: [
    { level: 0, id: "0", label: "全体", takeaway: "", value: 1, parent: "", density_rank_percentile: 0 },
    { level: 1, id: "1", label: "まちづくり", takeaway: "", value: 1, parent: "0", density_rank_percentile: 0 },
  ],
  comments: {},
  propertyMap: {},
  overview: "概要",
  config: { question: "問い", intro: "" },
} as unknown as Result;

function mockFetch(result: Result) {
  global.fetch = jest.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith("https://fonts.googleapis.com/")) {
      return new Response("src: url(https://fonts.example/a.woff2) format('woff2');");
    }
    if (url.startsWith("https://fonts.example/")) return new Response(new ArrayBuffer(8));
    return new Response(JSON.stringify(result), { status: 200 });
  }) as unknown as typeof fetch;
}

// ImageResponse は mock なので、渡された要素を HTML に描画して Stats まで実行させる
async function renderOpImage(result: Result) {
  mockFetch(result);
  (ImageResponse as unknown as jest.Mock).mockClear();
  await OpImage("report");
  const element = (ImageResponse as unknown as jest.Mock).mock.calls[0][0] as ReactElement;
  return renderToStaticMarkup(element);
}

describe("OpImage の件数表示", () => {
  it("入力コメント数があれば表示する", async () => {
    const html = await renderOpImage({ ...legacyResult, comment_num: 1234 });
    expect(html).toContain("1,234");
    expect(html).toContain("コメント数");
  });

  it("comment_num の無い旧形式のレポートでも画像を組み立てられ、コメント数の欄を出さない（#1275）", async () => {
    const html = await renderOpImage(legacyResult);
    expect(html).not.toContain("コメント数");
    expect(html).toContain("抽出した議論数");
  });
});
