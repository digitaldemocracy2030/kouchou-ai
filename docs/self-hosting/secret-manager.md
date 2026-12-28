# API キーを 1Password から渡す（任意）

AI の API キーを `.env` に直接書く代わりに、1Password から渡せます。**1Password は必須ではありません。** `.env` にキーを書く方法も、これまでどおり使えます。

## 準備

1. [1Password CLI](https://developer.1password.com/docs/cli/get-started/)（`op`）を入れ、サインインします。
2. API キーを 1Password に保存し、[参照](https://developer.1password.com/docs/cli/secret-references/)（`op://保管庫/項目/フィールド`）を調べます。
3. `.env` に、キーの代わりに参照を書きます。

```dotenv
OPENAI_API_KEY="op://Private/OpenAI/credential"
```

認証付きのローカル LLM のキー（`LOCAL_LLM_API_KEY`）を使う場合は、キーを送ってよい接続先を `.env` の `LOCAL_LLM_ALLOWED_BASE_URLS` に必ず書いてください。空のままだと、どの接続先にもキーが送られます。詳しくは[ローカルLLMの認証付きゲートウェイ](../development/local-llm-gateway.md)を参照してください。

## Docker で使う

`.env` に次の 2 行を足します。

```dotenv
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE=compose.yaml:compose.secrets-from-env.yaml
```

あとは、いつもの起動コマンドの前に `op run --env-file=.env --` を付けます。

```bash
op run --env-file=.env -- docker compose up -d
```

- コンテナを作る・作り直す時（`up`）は、毎回 `op run` を付けてください。付け忘れると、`op://...` という文字列がそのままキーとして送られ、認証エラーになります。
- `docker compose` に `-f` を付けると、`.env` の `COMPOSE_FILE` は使われません。`-f` で起動する時は、`-f compose.secrets-from-env.yaml` も足してください。例えば [GPU の無い PC でローカル LLM を動かす](local-llm-pc-requirements.md)時は、次のようにします。

    ```bash
    op run --env-file=.env -- docker compose -f compose.yaml -f compose.cpu.yaml -f compose.secrets-from-env.yaml --profile ollama up -d
    ```

- 対象は OpenAI、Gemini、OpenRouter、認証付きのローカル LLM、Azure OpenAI の API キーです。`ADMIN_API_KEY` などのほかの値は `.env` に直接書いてください。
- キーは `.env` には残りませんが、コンテナの設定には入ります。その PC で Docker を操作できる人は `docker inspect` で見られます。

## Azure へのデプロイには使えません

[Makefile で Azure にデプロイする](../deployment/azure.md)場合は、`.env` の `OPENAI_API_KEY` に、参照ではなくキーそのものを書いてください。`make` は環境変数より `.env` の値を優先するので、`op run` を付けても `op://...` という文字列がそのまま Azure に設定されます。

## CLI で使う

CLI（`kouchou-analyze`）は、上の Docker 用の設定なしで使えます。

```bash
op run --env-file=.env -- kouchou-analyze --config config.json
```

## ほかのツールを使う

環境変数を設定してからコマンドを実行できるツールなら、同じように使えます。広聴AIは、環境変数があれば `.env` より優先します（Docker では、上の 2 行の設定が必要です。Makefile での Azure へのデプロイは除きます）。
