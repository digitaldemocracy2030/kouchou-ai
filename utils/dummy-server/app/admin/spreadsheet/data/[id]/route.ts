import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { NextResponse } from "next/server";

// E2E 専用。取り込んだことにしたスプレッドシートの行を返す。
export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  const apiKey = request.headers.get("x-api-key");
  if (!apiKey || apiKey !== process.env.ADMIN_API_KEY) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }
  const { id } = await context.params;
  if (process.env.E2E_TEST !== "true" || !id.startsWith("e2e-create-")) {
    return NextResponse.json({ detail: "Not Found" }, { status: 404 });
  }
  const fixturePath = resolve(process.cwd(), "../../test/e2e/fixtures/admin/spreadsheet-rows.json");
  const comments = JSON.parse(await readFile(fixturePath, "utf-8"));
  return NextResponse.json({ status: "success", file_name: id, comments, total: comments.length });
}
