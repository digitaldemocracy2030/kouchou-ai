// 管理画面が api の管理向け API を呼ぶときのキー。サーバー側（Server Action / Route Handler / Server Component）だけで読み、
// クライアントのコードからは import しない（#547）。
// ADMIN_API_KEY を正とし、旧名の NEXT_PUBLIC_ADMIN_API_KEY は ADMIN_API_KEY を設定していない既存の環境のためだけに読む。
// 旧名は次のメジャーリリースで廃止する。
export function getAdminApiKey(): string {
  return process.env.ADMIN_API_KEY || process.env.NEXT_PUBLIC_ADMIN_API_KEY || "";
}
