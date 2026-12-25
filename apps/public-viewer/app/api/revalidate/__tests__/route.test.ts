/**
 * @jest-environment node
 */
import { revalidateTag } from "next/cache";
import { NextRequest } from "next/server";
import { POST } from "../route";

jest.mock("next/cache", () => ({ revalidateTag: jest.fn() }));

describe("POST /api/revalidate", () => {
  const originalSecret = process.env.REVALIDATE_SECRET;

  beforeEach(() => {
    process.env.REVALIDATE_SECRET = "test-secret";
    (revalidateTag as jest.Mock).mockClear();
  });

  afterAll(() => {
    process.env.REVALIDATE_SECRET = originalSecret;
  });

  it("stale-while-revalidate ではなく即時に失効させる（非公開化・削除の直後に古いレポートを返さない）", async () => {
    const request = new NextRequest("http://localhost/api/revalidate", {
      method: "POST",
      body: JSON.stringify({ tag: "report-test-slug", secret: "test-secret" }),
    });
    const response = await POST(request);
    expect(response.status).toBe(200);
    expect(revalidateTag).toHaveBeenCalledWith("report-test-slug", { expire: 0 });
    const body = await response.json();
    expect(body.method).not.toBe("force");
  });

  const sentBodies: Record<string, string>[] = [{}, { secret: "" }, { secret: "revalidate-secret" }];
  it.each([undefined, ""].flatMap((configured) => sentBodies.map((sent) => [configured, sent] as const)))(
    "REVALIDATE_SECRET が未設定（%p）なら、どの要求も 401 にしてキャッシュを失効させない",
    async (configured, sent) => {
      if (configured === undefined) {
        // process.env に undefined を代入すると文字列 "undefined" になるので、キーごと消す
        Reflect.deleteProperty(process.env, "REVALIDATE_SECRET");
      } else {
        process.env.REVALIDATE_SECRET = configured;
      }
      const request = new NextRequest("http://localhost/api/revalidate", {
        method: "POST",
        body: JSON.stringify({ tag: "report-test-slug", ...sent }),
      });
      const response = await POST(request);
      expect(response.status).toBe(401);
      expect(revalidateTag).not.toHaveBeenCalled();
    },
  );
});
