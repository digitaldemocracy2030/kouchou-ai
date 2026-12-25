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

  const post = (body: string) => POST(new NextRequest("http://localhost/api/revalidate", { method: "POST", body }));

  it.each([{}, { secret: "" }, { secret: "wrong" }, { secret: "test-secret " }])(
    "設定した秘密と違う要求（%j）は 401 にしてキャッシュを失効させない",
    async (sent) => {
      const response = await post(JSON.stringify({ tag: "report-test-slug", ...sent }));
      expect(response.status).toBe(401);
      expect(revalidateTag).not.toHaveBeenCalled();
    },
  );

  it("tag の無い要求は 400 にし、成功と返さない", async () => {
    const response = await post(JSON.stringify({ secret: "test-secret" }));
    expect(response.status).toBe(400);
    expect(revalidateTag).not.toHaveBeenCalled();
  });

  it("成功したときは、失効させたタグを返す", async () => {
    const response = await post(JSON.stringify({ tag: "meta", secret: "test-secret" }));
    expect(await response.json()).toMatchObject({ revalidated: true, tag: "meta" });
  });
});
