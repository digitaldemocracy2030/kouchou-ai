import { NextResponse } from "next/server";

// E2E 専用。admin の Server Action が送った取り込みリクエストを、レポートID（file_name）ごとに保存して返す。
// Google にはアクセスしない。
const submittedImports = new Map<string, unknown>();

function isAuthorized(request: Request) {
  const apiKey = request.headers.get("x-api-key");
  return Boolean(apiKey) && apiKey === process.env.ADMIN_API_KEY;
}

function isE2eId(value: unknown): value is string {
  return typeof value === "string" && value.startsWith("e2e-create-");
}

export async function POST(request: Request) {
  if (!isAuthorized(request)) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }
  if (process.env.E2E_TEST !== "true") {
    return NextResponse.json({ detail: "Not Found" }, { status: 404 });
  }
  const body = await request.json().catch(() => null);
  if (!isE2eId(body?.file_name)) {
    return NextResponse.json({ detail: "Invalid E2E report ID" }, { status: 400 });
  }
  submittedImports.set(body.file_name, body);
  return NextResponse.json({
    status: "success",
    message: "スプレッドシートのインポートが完了しました",
    file_path: `inputs/${body.file_name}.csv`,
    file_name: body.file_name,
  });
}

// テストから、admin のサーバー側が送った本文を確かめる
export async function GET(request: Request) {
  if (!isAuthorized(request)) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 });
  }
  const submittedId = new URL(request.url).searchParams.get("e2eSubmittedId");
  const body = submittedId === null ? undefined : submittedImports.get(submittedId);
  if (body === undefined) {
    return NextResponse.json({ detail: "Not Found" }, { status: 404 });
  }
  return NextResponse.json(body, { headers: { "Cache-Control": "no-store" } });
}
