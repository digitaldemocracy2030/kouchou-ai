# @kouchou-ai/admin

デジタル民主主義2030 ブロードリスニングの管理者用フロントエンドです

## Usage

```
pnpm install
pnpm run build
pnpm start
```

## Environment variables

- `NEXT_PUBLIC_CLIENT_BASEPATH`
    - public-viewer が動作するエンドポイント
- `NEXT_PUBLIC_API_BASEPATH`
    - api が動作するエンドポイント
- `ADMIN_API_KEY`
    - api の管理向けAPIを呼ぶときのAPIキー。api の `ADMIN_API_KEY` と同じ値を設定する
    - 管理画面のサーバー側（Server Action / Route Handler / Server Component）だけが読み、ブラウザには渡さない。ブラウザから呼ぶ処理（進捗の確認・モデル一覧・再利用設定）は `/api/admin/...` の Route Handler が中継する
    - ビルド時ではなく実行時に読まれるので、admin を動かす環境（コンテナ等）の環境変数として渡す
- `NEXT_PUBLIC_ADMIN_API_KEY`（旧名・非推奨）
    - `ADMIN_API_KEY` が無い既存の環境のためだけに読む。次のメジャーリリースで廃止する
- `BASIC_AUTH_USERNAME`
    - basic 認証のユーザー名 (空欄の場合は認証スキップ)
- `BASIC_AUTH_PASSWORD`
    - basic 認証のパスワード (空欄の場合は認証スキップ)
