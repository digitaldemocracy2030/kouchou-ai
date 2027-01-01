# クイックスタートガイド

このガイドでは、`kouchou-ai-analysis-core` パッケージを使用してCSVファイルのコメントを分析する手順を説明します。

AIエージェントにCSVの準備から根拠つきの報告まで任せる場合は、[広聴AI CLIのSkill](https://github.com/digitaldemocracy2030/kouchou-ai/blob/main/skills/kouchou-ai-analyze/SKILL.md)をエージェントに読み込ませてください。動作確認用の架空CSVも同梱しています。

## 前提条件

- Python 3.12 以上
- OpenAI API キー（ChatGPT Plus とは別に API の課金設定が必要です。[APIの課金と429エラー](../self-hosting/api-billing-and-rate-limits.md)を参照）

## 1. インストール

```bash
# 仮想環境の作成（推奨）
python3.12 -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate  # Windows

# パッケージのインストール
pip install 'kouchou-ai-analysis-core[embeddings,clustering]'
```

インストールの確認：

```bash
kouchou-analyze --version
```

`kouchou-ai-analysis-core` の base install だけでも `import analysis_core` や dry-run は可能ですが、通常の分析パイプラインでは local embedding / clustering 関連 dependency が必要です。迷ったら `"[embeddings,clustering]"` 付きで入れるのが安全です。

## 2. 入力CSVの準備

CSVファイルには以下のカラムが必要です：

| カラム名 | 必須 | 説明 |
|---------|------|------|
| `comment-id` | ✅ | コメントの一意なID。同じ値の行が複数あると、分析を始める前にエラーになります |
| `comment-body` | ✅ | コメント本文 |
| その他 | - | 任意の列。レポートの属性（絞り込みの条件）になるのは、`attribute_age` のように名前が `attribute_` で始まる列だけです |

アンケートやパブリックコメントの CSV は、[アンケートやパブリックコメントの CSV を用意する](prepare-csv.md)を参照してください。

会議の文字起こしから CSV を作る場合は、[会議の文字起こしを分析する](meeting-transcript.md)を参照してください。

例：`inputs/my-comments.csv`

```csv
comment-id,comment-body,source
1,公園に新しい遊具がほしいです,アンケート
2,駅前の駐輪場を増やしてください,メール
3,保育園の待機児童を解消してほしい,アンケート
4,自転車の通行レーンを整備してください,メール
5,子育て支援を充実させてください,アンケート
```

## 3. 設定ファイルの作成

`config.json` を作成します：

```json
{
  "name": "市民意見分析",
  "question": "市民からどのような意見が寄せられていますか？",
  "input": "my-comments",
  "model": "gpt-5.6-luna",
  "provider": "openai",
  "is_embedded_at_local": false,
  "extraction": {
    "workers": 3,
    "limit": 100
  }
}
```

`hierarchical_clustering.cluster_nums` は省略可能です。省略した場合は、extraction 後の argument 数に基づいておすすめ値が自動計算されます。

### 設定項目の説明

| 項目 | 説明 |
|------|------|
| `name` | レポートの名前 |
| `question` | 分析の問い（概要生成に使用） |
| `input` | CSVファイル名（拡張子なし、`inputs/` からの相対パス） |
| `model` | 使用するLLMモデル（`gpt-5.6-luna`, `gpt-5.6-terra` など。省略すると `gpt-5.6-luna`） |
| `provider` | LLMプロバイダー（`openai`, `azure`, `gemini`, `openrouter`, `local`, `anthropic`） |
| `is_embedded_at_local` | ローカルでエンベディングを行うか |
| `embedding.model` | 埋め込みモデル。チャット用の `model` とは独立に指定でき、省略時は `text-embedding-3-small`。`provider` が `openai` の場合は `text-embedding-3-small` / `text-embedding-3-large` が選択可能（`gemini` は自動的に `gemini-embedding-001` に解決、`is_embedded_at_local: true` ではローカル埋め込みを使用） |
| `purpose` | 分析の用途（`general` / `public_comment`）。省略時は `general`。`public_comment` は[パブリックコメントを分析する](#パブリックコメントを分析する実験的)を参照 |
| `extraction.workers` | 並列処理数 |
| `extraction.limit` | 処理するコメント数の上限。空のコメントを除いた先頭からこの件数だけを分析し、超えた分は分析しない（警告を出す）。省略時は 1000。全件を分析するにはコメント数以上の値を指定する |
| `extraction.sample_seed` | 乱数シード（0 以上の整数）。指定すると、先頭からではなく無作為に `limit` 件を選ぶ。使い方は[一部の回答で試してから全件を分析する](#一部の回答で試してから全件を分析する) |
| `hierarchical_clustering.cluster_nums` | 階層クラスタリングの各レベルのクラスター数。省略時は extraction 後の argument 数からおすすめ値を自動計算 |
| `hierarchical_clustering.random_seed` | UMAP の学習と KMeans の乱数シード。省略または `null` でシードを固定せずに実行 |
| `llm_grouping.random_seed` | LLM 直接グルーピングの散布図に使う UMAP の乱数シード |

## 4. 環境変数の設定

OpenAI API キーを設定します：

```bash
export OPENAI_API_KEY="sk-your-api-key-here"
```

または `.env` ファイルを作成：

```
OPENAI_API_KEY=sk-your-api-key-here
```

API キーを `.env` に直接書きたくない場合は、[1Password から渡す](../self-hosting/secret-manager.md#cli-で使う)こともできます（任意）。

`provider` を `openrouter` にする場合は、`OPENAI_API_KEY` の代わりに `OPENROUTER_API_KEY` を設定します。OpenRouter には埋め込みの API がないので、`config.json` で `"is_embedded_at_local": true` も指定します（指定しないと開始時にエラーになります）。`model` は OpenRouter のモデル ID（`author/slug` の形。例: `"model": "openai/gpt-4o-mini"`）で書きます。上の例の `gpt-5.6-luna` のままでは、名前を変換せずに送るので OpenRouter に受け付けられません。

```
OPENROUTER_API_KEY=sk-or-your-api-key-here
```

## 5. 分析の実行

### ディレクトリ構成

```
my-project/
├── config.json
├── inputs/
│   └── my-comments.csv
└── outputs/          # 自動生成される
```

`config.json` の `"input": "my-comments"` は、既定では `inputs/my-comments.csv` を指します。別ディレクトリを使いたい場合は `--input-dir` と `--output-dir` で filesystem 上の基準パスを切り替えます。

```bash
kouchou-analyze \
  --config /path/to/project/config.json \
  --input-dir /path/to/project/inputs \
  --output-dir /path/to/project/outputs
```

### 実行前の確認（dry-run）

```bash
kouchou-analyze --config config.json --dry-run
```

出力例：
```
Execution Plan:
----------------------------------------
  [RUN] extraction: no trace of previous run
  [RUN] embedding: no trace of previous run
  [RUN] hierarchical_clustering: no trace of previous run
  [RUN] hierarchical_initial_labelling: no trace of previous run
  [RUN] hierarchical_merge_labelling: no trace of previous run
  [RUN] hierarchical_overview: no trace of previous run
  [RUN] hierarchical_aggregation: no trace of previous run
  [RUN] hierarchical_visualization: no trace of previous run
```

`--dry-run` は単に plan を表示するだけでなく、current CLI path に対する **cheap preflight** も兼ねます。`config.json` の構造、解決された input CSV の存在、入力ヘッダ（最低 `comment-id`, `comment-body`）がここで確認されます。API key 検証や実際のパイプライン実行は行いません。

`hierarchical_visualization` ステップは自己完結型の `report.html` を生成します（Plotly CDN のみ参照、データは inline）。これは CLI でのローカル確認用補助 HTML であり、canonical output は `hierarchical_result.json` です。HTML を生成したくない場合は `--without-html` を指定してください。

### validation only

設定だけ、あるいは入力 CSV だけを明示的に検証したい場合は次を使います。

```bash
kouchou-analyze --config config.json --validate-config
kouchou-analyze --config config.json --validate-input
```

`--validate-input` は current execution path で本当に入力 CSV が必要な場合だけ `inputs/<input>.csv` を検証します。たとえば `--only hierarchical_visualization` のような再利用経路では、入力 CSV を必須にしません。

### 分析の実行

```bash
kouchou-analyze --config config.json
```

実行中の出力：
```
Starting pipeline execution...
  Config: config.json
  Output: outputs

Running step: extraction
100%|██████████| 5/5 [00:08<00:00,  1.67s/it]
Running step: embedding
Running step: hierarchical_clustering
Running step: hierarchical_initial_labelling
Running step: hierarchical_merge_labelling
Running step: hierarchical_overview
Running step: hierarchical_aggregation

Pipeline completed successfully!
Duration: 45.16 seconds
Total token usage: 11765
Output directory: outputs/config
```

## 6. 結果の確認

出力ディレクトリ構成：

```
outputs/config/
├── hierarchical_result.json    # 最終結果（Webビューア用 / report.html の元データ）
├── report.html                 # CLI ローカル確認用の自己完結型 HTML
├── hierarchical_overview.txt   # AI生成の要約テキスト
├── hierarchical_clusters.csv   # クラスタリング結果
├── hierarchical_initial_labels.csv
├── hierarchical_merge_labels.csv
├── llm_grouping_assignment_summary.json  # LLM grouping の時だけ：割り当てが決まらなかった件数
├── args.csv                    # 抽出された意見
├── embeddings.pkl              # 埋め込みベクトル
├── relations.csv
└── hierarchical_status.json    # 実行ステータス
```

### `report.html` の確認

ブラウザで開くだけで散布図と階層クラスタを閲覧できます。pnpm / Node / docker 不要、API サーバ不要、`file://` でも動作します。

```bash
open outputs/config/report.html  # macOS
# xdg-open outputs/config/report.html  # Linux
```

`config.json` の `hierarchical_visualization` に出典 URL のテンプレートと HTML のタブタイトルを任意で設定できます。

```json
{
  "hierarchical_visualization": {
    "report_url_pattern": "https://example.com/comments/{comment_id}",
    "report_html_title": "住民アンケートの分析結果"
  }
}
```

`report_url_pattern` を指定すると、個別の URL がない意見には `{comment_id}` を差し込んだ出典リンクが付き、散布図の点から開けます。`report_html_title` を省略するとレポート名を使います。設定を変更して CLI を再実行すると HTML が更新されます。

`report.html` は CLI の補助出力であり、Web 配信やストレージ同期の canonical artifact ではありません。プロダクトの viewer は `hierarchical_result.json` を入力として描画します。

### 意見が取り出されなかった回答の確認

`config.json` に `"is_pubcom": true` を書くと、意見と元の回答を並べた `final_result_with_comments.csv` と、意見が 1 件も取り出されなかった回答の一覧 `comments_without_opinions.csv` も出力されます。後者の `reason` が「要確認：意見が取り出されなかった」の行は、質問などが落ちていることがあるので、本文を読んで確かめてください。どちらのファイルにも回答の原文が入るので、公開物に含めないでください。列の説明は[プラグインの出力データ構造](../development/plugin-output-data-structures.md)にあります。

### 要約の確認

```bash
cat outputs/config/hierarchical_overview.txt
```

### 結果JSONの確認

```python
import json

with open('outputs/config/hierarchical_result.json', encoding='utf-8') as f:
    data = json.load(f)

print(f"第1階層のクラスター数: {sum(1 for c in data['clusters'] if c['level'] == 1)}")
print(f"コメント数: {data['comment_num']}")
print(f"要約: {data['overview']}")
```

## 7. CLIオプション一覧

```bash
kouchou-analyze --help
```

| オプション | 説明 |
|-----------|------|
| `--config`, `-c` | 設定ファイルのパス（必須） |
| `--dry-run` | cheap preflight 後に実行計画を表示して終了 |
| `--validate-config` | config の構造だけ検証して終了 |
| `--validate-input` | 入力 CSV の存在、必須カラム、有効な意見分類・スコアとの属性名の衝突を検証して終了 |
| `--force`, `-f` | 全ステップを強制再実行 |
| `--only`, `-o` | 特定のステップのみ実行 |
| `--without-html` | HTML生成をスキップ |
| `--output-dir` | 出力ディレクトリ（デフォルト: `outputs`） |
| `--input-dir` | 入力ディレクトリ（デフォルト: `inputs`） |

## 8. トラブルシューティング

### `Unknown provider: None`

古い版の analysis-core で、`provider` を書いていない（または `null` の）設定ファイルを使うと出ます。現在の版では `provider` を省略すると `openai` として扱います。古い版を使う場合は、設定ファイルに `"provider": "openai"` を追加してください。

### `'is_embedded_at_local'` エラー

設定ファイルに `"is_embedded_at_local": false` を追加してください。

### `Job already running`

```
Job already running and locked. Try again in 5 minutes.
```

このエラーは、出力先（`outputs/<設定ファイル名>/`。`--output-dir` を指定した場合はその下）の `hierarchical_status.json` で `status` が `running` のままになっていて、ロックの期限（`lock_until`）がまだ切れていないときに出ます。ロックの期限は、実行の進み具合が記録されるたびに「その時点から 5 分後」へ延びます。Ctrl+C で止めた場合は通常、中断として記録されるため、このエラーにはなりません。強制終了（`kill -9` や端末・コンテナの終了など）の直後か、別のプロセスが同じ設定で実際に実行中のときに出ます。

次の順に対処してください。

1. 別の端末などで、同じ設定の分析が動いていないか確認します。動いている場合は、終わるまで待ちます。
2. 動いていなければ、最後の記録から 5 分待って同じコマンドを再実行します。完了済みのステップ（抽出・埋め込みなど）はそのまま再利用され、続きから実行されます（`--dry-run` で `[SKIP] extraction: nothing changed` のように確認できます）。
3. すぐに再開したい場合は、別のプロセスが動いていないことを確かめたうえで、`hierarchical_status.json` の `"status": "running"` を `"status": "error"` に書き換えてから再実行します。

出力ディレクトリや `hierarchical_status.json` は削除しないでください。完了済みステップの記録が消えるため抽出から全件やり直しになり、抽出・埋め込みの API 料金がもう一度かかります。前回の結果も失われます。最初からすべてやり直したい場合は、ロックが切れてから `--force` を付けて実行してください（この場合も API 料金がもう一度かかります）。

### API レート制限（429）

429 エラーには、残高不足（`insufficient_quota`。エラー文に `You exceeded your current quota` を含む）と、レート制限（`Rate limit reached for ...`）の 2 種類があります。見分け方と対処の詳細は[APIの課金と429エラー](../self-hosting/api-billing-and-rate-limits.md)を参照してください。

- **残高不足**: 自動では直りません。OpenAI Platform の Billing で残高と利用上限（usage limit）の両方を確認し、残高が無ければクレジットを購入、上限に達していれば上限を見直してから再実行してください。
- **レート制限（チャット要求）**: 2026-10-27 以降の `main`（analysis-core 0.2.0 より後）では、抽出・意見分類・ラベル生成・要約のチャット要求が 429 を受けると待って送り直し、同時に送る数も自動で下げるので、多くの場合は何もしなくても完走します。各工程の `workers` は同時に送る数の「上限」として扱われます。それでも 429 が続く場合や、それ以前の版を使っている場合は、失敗した工程の `workers` を小さくしてください（例: `1`）。設定は工程ごとに分かれていて、抽出は `extraction.workers`、意見分類は `opinion_classification.workers`、ラベル生成は `hierarchical_initial_labelling.workers` / `hierarchical_merge_labelling.workers`、LLM grouping は `llm_grouping.workers` です（`extraction.workers` を下げても他の工程には効きません）。完了済みのステップは再利用されるので、上の `Job already running` の項と同様に続きから再実行できます。
- **レート制限（埋め込み）**: 埋め込み（`embedding` ステップ）の要求はこの自動調整の対象外で、SDK の短い再試行だけです。429 で失敗した場合は時間をおいて再実行してください（完了済みの抽出は再利用されます）。`is_embedded_at_local: true` でローカル埋め込みに切り替えると、外部 API のレート制限を受けません。

## 9. 発展的な使い方

### 一部の回答で試してから全件を分析する

プロンプトを決める前に、少ない件数で試すと、待ち時間と費用を抑えられます。`extraction.limit` だけを指定すると先頭から選ぶので、日付順や属性順に並んだデータでは偏ります。`extraction.sample_seed` も指定すると、無作為に選びます。

```json
{
  "extraction": {
    "limit": 100,
    "sample_seed": 42
  }
}
```

抽出の結果だけを見るなら、`--only extraction` を付けて実行し、`args.csv` を確かめます。

```bash
kouchou-analyze --config trial.json --only extraction
```

- 同じシードなら、同じ回答が選ばれます。プロンプトだけを変えた設定ファイルを別の名前で作ると、同じ回答で結果を比べられます（出力先は設定ファイルの名前で決まります）。
- 同じシードで `limit` を増やすと、前に選んだ回答を含んだまま件数が増えます。
- `limit` か `sample_seed` を変えて実行すると、抽出からやり直しになります。試した分の抽出結果は使い回しません。
- 全件を分析する時は、`limit` を回答数以上にします。`cluster_nums` は、試す時は省略すると、意見の数に合わせて決まります。
- 一部だけを分析したレポートの調査概要には、「空でない回答○件から無作為に選んだ○件だけの結果です」と入ります（`sample_seed` が無ければ「先頭○件だけ」）。以前に `limit` で一部だけを分析したレポートも、集計をやり直すとこの文が入ります。翻訳を付けている場合は、調査概要の訳が外れるので、`kouchou-translate` をやり直してください。

少ない件数の結果は、プロンプトを確かめるためのものです。少数意見があるかどうかや、意見の割合の判断には使わないでください。たとえば全体の 1% の人が持つ意見は、100 件を選んだ時、約 37% の確率で 1 件も入りません。

### 処理時間と token 数の要約を表示する

モデルごとの処理時間と token 数を、ほかの人と比べたり共有したりできる形で表示します。

```bash
kouchou-usage-summary outputs/config
```

表示するだけで、ファイルへの保存も外部への送信もしません。共有するかどうかは、内容を読んでから自分で決めてください。analysis-core 0.4.0 より後の `main` で使えます（PyPI の 0.4.0 には入っていません）。

| 出るもの | 出ないもの |
|---|---|
| analysis-core の版、実行した年月、AI の提供元、分析方式、用途 | 問い、イントロ、プロンプト、意見やラベルの本文 |
| 回答と意見のおおよその件数 | レポート名、入力ファイル名、パス、正確な日時 |
| 工程ごとのモデル、時間、token 数、`workers` | 接続先、API キー、エラー文、属性名 |

- 件数・時間・token 数は、有効数字 2 桁に丸めます。公開レポートの正確な件数と突き合わせて、組織を特定されるのを防ぐためです。
- モデル名は、公式の名前の形に合う時だけ出し、合わなければ「非表示」にします。Azure は実際のモデルが記録に残らないため、ローカル LLM は自由に名前を付けられるため、常に「非表示」です。
- 「回答」は入力の行数です。空の回答も数えるので、実際に分析した件数より多いことがあります。
- 一部の工程だけを再実行したレポートでは、前から残っている工程は「以前」と表示し、合計に入れません。
- 分析が完了していないレポートの要約は出せません。
- 時間は、AI の利用枠、`workers`、回線、混み具合でも大きく変わります。モデルだけの差とは限りません。

### パブリックコメントを分析する（実験的）

既定の抽出は意見を取り出すためのもので、質問を落としたり、「〜すべき」という要望に書き換えたりすることがあります。寄せられた質問も残したい時は、`config.json` に `purpose` を足します。

```json
{
  "purpose": "public_comment",
  "extraction": {
    "limit": 5000
  }
}
```

書いていない項目の既定値が、次のように変わります。

| 項目 | `public_comment` での既定値 |
|------|------|
| `extraction.prompt` | 質問を疑問の形のまま残し、案のページや章の指定も残すように指示するプロンプト |
| `is_pubcom` | `true`。[原文つきの CSV と、意見が取り出されなかった回答の一覧](#意見が取り出されなかった回答の確認)を出力する |

- 自分で書いた値が優先されます。`extraction.prompt` を書くと、パブリックコメント用のプロンプトは使われません。CSV が不要なら `"is_pubcom": false` と書きます。
- 出力される CSV には回答の原文が入ります。公開物に含めないでください。
- `extraction.limit` の既定値は 1000 のままです。回答が 1000 件を超える時は、件数以上の値を指定してください。
- 分析済みの設定に `purpose` を足すと、抽出からやり直しになり、LLM の費用がかかります。`--dry-run` で事前に確かめられます。`--only` で後の工程だけを動かすと、前の抽出結果がそのまま使われます。

確かめたのは、自治体が公表した結果 3 件を提出に近い形に戻し、1 つのモデル（gemma-4-31B）で抽出した範囲だけです。質問が落ちたり書き換わったりすることは減りましたが、意見を細かく分けすぎることや、言い回しが変わることがあります。1 つの回答の一部だけが落ちた場合は、一覧にも出ません。公表などに使う前に、原文と照らし合わせてください。

### 保存済みの埋め込みでクラスタリングを比較する

同じ意見と埋め込みからクラスタ数などの設定差を比較するときは、CLI の設定ファイルで乱数シードを指定できます。`hierarchical_clustering.random_seed` は UMAP の学習と KMeans に効きます。`analysis_mode` が `llm_grouping` の場合は `llm_grouping.random_seed` を使います。この場合の対象は散布図の UMAP 座標です。LLM による抽出・割り当て・ラベル生成の結果には揺れが残ります。

設定ファイルを次のように書きます。

```json
{
  "input": "my-comments",
  "question": "住みやすい街にするには？",
  "hierarchical_clustering": {
    "cluster_nums": [3, 9],
    "random_seed": 42
  }
}
```

- シードは 0 以上 4,294,967,295 以下の整数です。省略または `null` の場合は UMAP の並列実行を使えます。シードを指定すると UMAP の学習はシングルスレッドになり、時間がかかることがあります。
- シードの変更や解除で対象の工程が再実行されます。LLM 直接グルーピングでは、座標の再計算とともに LLM によるグループ割り当ても実行されます。
- 同じ入力順の `args.csv` と `embeddings.pkl` を使います。`--reuse-from` で既存の出力を参照し、`--dry-run` で抽出と埋め込みが `SKIP` になることを確認してください。参照元には `relations.csv` と `hierarchical_status.json` も必要です。
- 座標とクラスタ ID を直接比較するには、別名の設定ファイルでクラスタリングだけ実行し、出力先の `hierarchical_clusters.csv` を `arg-id` ごとに照合します。

```bash
kouchou-analyze --config comparison.json --reuse-from baseline --only hierarchical_clustering
```

- 出力の `hierarchical_status.json` の `completed_jobs` に、実行した工程の `params.random_seed` が残ります。比較時には設定ファイル、参照元の成果物、analysis-core のリリース版またはコミット、Python・OS・CPU と依存ライブラリの版（`python -m pip freeze`）も控えてください。異なる実行環境では、同じシードでも結果が変わる場合があります。
- `reuse_umap_model` を同時に指定すると、投影は保存済みモデルの設定で行い、このシードは KMeans に適用します。異なるデータを同じ座標平面に並べるときは、次の節のモデル再利用を使います。

### UMAP 平面を使い回す（別レポートと同じ散布図座標にそろえる）

散布図の点の配置は UMAP による次元圧縮で決まりますが、UMAP は確率的なため、**同じデータでも実行するたびに平面（軸・配置）が変わります**。そのため「先月のデータと今月のデータを同じ平面に並べて変化を見る」といった比較がしにくくなります。

CLI で分析を実行すると、使用した UMAP モデルが各レポートの出力先に `outputs/<レポート名>/umap_model.pkl` として保存されます（`hierarchical_clustering.save_umap_model` が `false` のときは保存しません。後述）。新しいレポートを作るときに既存レポートのモデルを指定すると、UMAP を学習し直さず（`fit_transform` ではなく）既存の平面へ `transform` で投影するため、**同じ座標平面上に別データを並べられます**。

> この機能は現状 CLI 専用です。WebUI（管理画面）からは提供していません。
> 管理画面で作成・複製したレポートは、既定で `save_umap_model: false` で実行されるため `umap_model.pkl` が無く、投影元には使えません（複製元の config ファイルに `save_umap_model: true` を明示していた場合だけは、複製でもその値を引き継いで保存します）。投影元にするレポートは CLI で作成してください。

`hierarchical_clustering.reuse_umap_model` に、使い回したい既存レポートを指定します。

```json
{
  "input": "report_october",
  "question": "10月のデータ",
  "hierarchical_clustering": {
    "reuse_umap_model": "report_september"
  }
}
```

`cluster_nums` は省略できます。省略した場合は「3. 設定ファイルの作成」と同じく、このレポートの argument 数からおすすめ値が自動計算されます（元レポートのクラスタ数は引き継ぎません）。元レポートと粒度をそろえたいときだけ明示してください。

`reuse_umap_model` には、次のいずれか 1 つの書き方で文字列を指定します。絶対パスはそのまま使います。レポート名・相対パスの場合は `outputs/<値>`、`outputs/<値>/umap_model.pkl` の順に探し、最初に見つかったファイルを使います:

| 書き方 | 解決されるパス | 用途 |
|--------|----------------|------|
| `"report_september"`（レポート名） | `outputs/report_september/umap_model.pkl` | 同じ `outputs` 配下の別レポートを使う（最も手軽） |
| `"report_september/umap_model.pkl"`（相対パス） | `outputs/report_september/umap_model.pkl` | 出力先配下のパスを明示する |
| `"/abs/path/umap_model.pkl"`（絶対パス） | そのまま | 別の場所に保存したモデルを使う |

注意点:

- **そろうのは点の座標だけです。意見グループの件数を並べて、増減と読まないでください。** 意見グループは新しいデータで分け直すので、境界・ID・ラベルが元レポートと変わります。同じ場所にある似た名前のグループでも、同じグループとは限りません。グループごとの増減を見たいときは、[期間ごとの増減を見る](#compare-periods)の方法を使います。
- **元レポートと同じ埋め込みモデル**（`embedding.model`）で生成した埋め込みが必要です。次元が一致しないとエラーで停止します。
- 指定した `umap_model.pkl` が見つからない場合は、黙って新しい平面を学習し直すのではなく、エラーで停止します（指定ミスに気づけるようにするため）。
- このレポート自身のモデルも `outputs/<レポート名>/umap_model.pkl` に保存されるため、さらに別のレポートの投影元として再利用できます。
- `"save_umap_model": false` を指定すると、このレポートの `umap_model.pkl` を保存しません（前回の実行で残ったものも削除します）。モデルには入力の埋め込みの写しが入り、件数に比例して大きくなる（数万件で GB 単位）ので、投影元に使わないレポートで容量を抑えたいときに指定します。
- 後から `save_umap_model` を `true` に戻しても、それだけでは clustering は再実行されず、モデルは作られません。`-f` や `--only hierarchical_clustering` で作り直すと UMAP を学習し直すので、平面は元のレポートの散布図とは別のものになります。投影元にしたいレポートは、最初から保存する設定で作ってください。

実行は通常どおりです:

```bash
kouchou-analyze --config report_october.json
```

### 期間ごとの増減を見る {#compare-periods}

先月と今月で、どの話題の意見が増えたかを見たいときは、全期間を 1 つの CSV にまとめて、1 回で分析します。期間は `attribute_` で始まる列に書きます。

```csv
comment-id,comment-body,attribute_month
2026-09-001,ベンチを増やしてほしいです,2026-09
2026-10-001,夜は暗いので街灯がほしいです,2026-10
```

どの期間の意見も同じグループに分かれるので、ビューアの属性フィルタで期間を選ぶと、同じグループの件数を期間どうしで比べられます。

- `extraction.limit` は、まとめた CSV の行数以上にします。省略すると、先頭の 1000 行だけを分析します。
- 件数は、回答した人の数ではなく、抽出した意見の数です。期間ごとの回答数が違うときは、件数だけでなく割合でも比べてください。
- 新しい期間を足して分析し直すと、グループも図も変わります。前に作ったレポートの件数とは比べず、新しいレポートの中で比べてください。

### LLM 直接グルーピングで使う意見の件数を変える

`analysis_mode` を `llm_grouping` にし、`llm_grouping.discovery_sample_size` と `llm_grouping.assignment_batch_size` を指定します。前者は分類枠を作るサンプルの最大件数（既定 200）、後者は割り当て 1 回の最大件数（既定 25）です。いずれも、元のコメントから抽出された意見を数えます。 以前の80件で再実行する場合は `discovery_sample_size` に `80` を指定してください。

```json
{
  "analysis_mode": "llm_grouping",
  "llm_grouping": {
    "discovery_sample_size": 300,
    "assignment_batch_size": 25
  }
}
```

`llm_grouping.use_all_arguments` を `true` にすると、分類枠の発見と割り当てにそれぞれ全件を 1 回のリクエストで渡します。指定カテゴリ分類では割り当てだけを行います。CSV 全体を抽出対象にするには、`extraction.limit` をコメント件数以上に設定してください。モデルの入力・出力上限を超える場合は、グルーピングを件数指定に戻して実行してください。

Web 版では、レポート作成画面の AI 設定で「分析方式」から「LLM直接グルーピング」を選ぶと、同じ件数設定と「全件を一度に読む（Long Context）」が表示されます。

### 所与の分類枠へ意見を分類する（指定カテゴリ分類 / LLM grouping）

あらかじめ決めたカテゴリに意見を割り当てたい場合は、`analysis_mode` を `llm_grouping` にし、`llm_grouping.predefined_groups` にカテゴリを与えます。クラスタを自動発見する代わりに、**枠は人間が与え、各意見の割当だけを LLM が行います**。

```json
{
  "input": "my-comments",
  "question": "住みやすい街にするには？",
  "analysis_mode": "llm_grouping",
  "llm_grouping": {
    "predefined_groups": [
      { "label": "交通", "description": "公共交通・道路・移動に関する意見" },
      { "id": "park", "label": "公園・緑地", "description": "公園整備や緑地に関する意見" },
      { "label": "子育て・教育", "description": "保育・学校・子育て支援に関する意見" }
    ]
  }
}
```

- 各カテゴリは `label`（必須）と `description`（任意だが推奨。割当精度が上がります）を持ちます。`id` を省略すると `g1`, `g2`, … が自動採番されます。`id` に `"0"` は使えません（結果の「全体」の id と重なるため）。
- **「その他」カテゴリは必ず自動で追加されます**（指定不要・削除不可）。どのカテゴリにも明確に当てはまらない意見は、無理に押し込めず「その他」に分類されます。「その他」に多くの意見が集まる場合は、分類枠に過不足があるサインです。
- ラベルを変えたい場合は `llm_grouping.other_group_label`（既定 `"その他"`）で指定できます。自分で同名または `id: "other"` のカテゴリを定義した場合は、それが受け皿として使われ二重には追加されません。
- LLM の応答に割り当てが無い意見や、存在しないカテゴリが返った意見は、その意見だけを最大 2 回聞き直します。それでも決まらなければ「その他」に入ります（`predefined_groups` を使わない自動グルーピングでは「未分類」というグループに入ります）。決まらなかった件数は、警告のログと、出力フォルダの `llm_grouping_assignment_summary.json` の `unresolved` で分かります。
- 散布図の座標は従来どおり埋め込みから計算されるため、ビューアはそのまま利用できます。

> この機能は現状 CLI 専用です。WebUI（管理画面）からの指定カテゴリ分類は今後の対応予定です。

### 意見ごとに侮辱・ヘイト表現 / 政策提案のラベルを付ける

意見1件ごとにLLMで yes/no のラベルを付け、ビューアの属性フィルタで絞り込めるようにします。意見1件につきLLM呼び出しが1回増えます。定義と注意点は [意見の分類ラベル](../development/opinion-classification.md) を参照してください。

```json
{
  "opinion_classification": {
    "enabled": true,
    "workers": 3
  }
}
```

出力は `opinion_classifications.csv`（意見ごとの `yes` / `no`）と `opinion_classification_summary.json`（件数と比率）です。比率はLLMの判定に基づく、定義に対する割合であり、人手で検証したものではありません。

ラベルは自分で定義することもできます（例: 「安全上確認すべき指摘」「業務の課題」「解決策・アイデア」）。`labels` に `id`・`name`・`includes`（任意で `excludes`）を持つオブジェクトを書くと、その定義からプロンプトを組み立てます。通常の分析はそのまま残り、ビューアの属性フィルタで各ラベルの yes / no を指定して絞り込めます。書き方は [意見の分類ラベル — ラベルを自分で定義する](../development/opinion-classification.md#user-defined-labels) を参照してください。

```json
{
  "opinion_classification": {
    "enabled": true,
    "labels": [
      { "id": "problem", "name": "業務の課題", "includes": "困っていること・うまくいっていないことを述べているもの" },
      { "id": "solution", "name": "解決策・アイデア", "includes": "課題への対応策や、こうするとよいという提案を述べているもの" }
    ]
  }
}
```

> 以前の `extraction.categories`（抽出と一緒に意見を分類する設定）は使えません。指定したまま分析すると、始める前にエラーになります。設定から取り除き、分類したい項目ごとに上の `labels` を定義してください。肯定・否定で分けたい場合は、下の `opinion_stance` を使えます。

### 意見ごとに賛否スコア・新規性スコアを付ける（任意）

意見 1 件ごとに数値の属性を足す任意ステップが 2 つあります。どちらも既定では無効で、有効にすると `hierarchical_result.json` の `arguments[].attributes` に数値が入り、公開ビューアの属性フィルタで範囲を指定して絞り込めます（「賛成の意見だけ」「珍しい意見の候補だけ」など）。詳細は [意見ごとのスコア](../development/opinion-scores.md) を参照してください。

```json
{
  "opinion_stance": {
    "enabled": true,
    "workers": 3,
    "target": "市内に新しい図書館を建設する計画"
  },
  "opinion_novelty": {
    "enabled": true,
    "method": "knn_distance",
    "k": 10
  }
}
```

`opinion_stance` は意見 1 件につき LLM 呼び出しが 1 回増えます（対象 `target` を省略するとレポートの `question` に対する賛否）。`opinion_novelty` は LLM を使わず、埋め込みから「他の意見からの遠さ」の順位（0.0〜1.0）を計算します。

### 特定の属性値を持つコメントの本文を隠す

元コメントの本文を公開する設定（`"enable_original_comments": true`）のとき、指定した値を持つコメントの本文だけを公開しません。入力 CSV の列名と、隠す値のリストを書きます。

```json
{
  "hierarchical_aggregation": {
    "hide_original_comments_where": {
      "source": ["internal"],
      "age": [0, 999]
    }
  }
}
```

- 以前の名前 `hidden_properties` も、同じ意味で使えます。両方に違う条件を書くと、分析を始める前にエラーになります。片方が空（`{}`）なら、もう片方の条件を使います。
- 隠れるのは本文だけです。そのコメントから抽出した意見は、散布図や一覧に出ます。意見も出したくないコメントは、分析の前に入力 CSV から除いてください。分析した後に除いた場合は、`--force` を付けて全工程をやり直してください。付けないと前回の抽出結果が使われ、除いたコメントの意見が残ります。
- `attribute_` で始まる列の値は、意見の属性としてレポートに出ます。値も出したくない列は、入力 CSV から除いてください。
- `is_pubcom` で作る `final_result_with_comments.csv` と `comments_without_opinions.csv` には、隠したコメントの本文も入ります。
- 数値で書いた値は、数として比べます（`10` は CSV の `10`・`10.0`・`010` に当たります）。文字列で書いた値（`"10"`）は、完全に一致するものだけに当たります。空欄は `""` と書きます。
- 入力 CSV に無い列を指定すると、分析を始める前にエラーになります。1 件も当たらない値があると、集計のログに警告が出ます。公開する前に確かめてください。

### Azure OpenAI を使用する

チャット用の環境変数が必要です。埋め込みも Azure で行う場合（`"is_embedded_at_local": false`）は、埋め込み用も必要です。どちらも `AZURE_OPENAI_*` ではありません。

```bash
# チャット（意見の抽出・ラベル付け・要約）
export AZURE_CHATCOMPLETION_ENDPOINT="https://your-resource.openai.azure.com"
export AZURE_CHATCOMPLETION_DEPLOYMENT_NAME="your-chat-deployment-name"
export AZURE_CHATCOMPLETION_VERSION="2024-10-21"
export AZURE_CHATCOMPLETION_API_KEY="your-key"
# 推論モデル（o 系 / GPT-5,6 系）をモデル名と違うデプロイ名で使う場合は、実モデル ID も設定する
# （推論モデルには temperature を送らないため。実モデル名とデプロイ名のどちらかが推論モデル名なら推論とみなす。
#   表示名ではなく gpt-5-mini のようなモデル ID を入れる。名前によらず指定するなら AZURE_CHATCOMPLETION_REASONING=true / false）
# export AZURE_CHATCOMPLETION_MODEL_NAME="gpt-5-mini"

# 埋め込み（"is_embedded_at_local": true なら不要）
export AZURE_EMBEDDING_ENDPOINT="https://your-resource.openai.azure.com"
export AZURE_EMBEDDING_DEPLOYMENT_NAME="your-embedding-deployment-name"
export AZURE_EMBEDDING_VERSION="2023-05-15"
export AZURE_EMBEDDING_API_KEY="your-key"
```

```json
{
  "provider": "azure",
  "model": "gpt-5.6-luna"
}
```

Azure では、実際に使うモデルは `model` ではなく、環境変数のデプロイ名で決まります。

### Gemini を使用する

```bash
pip install 'kouchou-ai-analysis-core[gemini,embeddings,clustering]'
export GEMINI_API_KEY="your-key"
```

```json
{
  "provider": "gemini",
  "model": "gemini-3.5-flash-lite"
}
```

### Anthropic (Claude) を使用する

抽出・ラベル・要約を Claude で行い、埋め込みは手元で計算します。CLI だけの機能で、管理画面からは選べません。

> 実際の Anthropic の API ではまだ動作を確かめていません（偽の応答を使ったテストだけ）。日本語の抽出・ラベルの品質も未確認です。最初は `extraction.limit` を 10 件ほどにして試してください。

```bash
pip install 'kouchou-ai-analysis-core[anthropic,embeddings,clustering]'
export ANTHROPIC_API_KEY="your-key"
```

```json
{
  "provider": "anthropic",
  "model": "claude-haiku-5-5",
  "is_embedded_at_local": true
}
```

- `model` は必須です。省略すると既定の GPT のモデル名になるので、開始時にエラーで止まります。モデル ID と価格は [Anthropic の価格ページ](https://platform.claude.com/docs/en/about-claude/pricing)を見てください。
- Anthropic には埋め込みの API がないので、`is_embedded_at_local` を `true` にします。
- 一部の工程だけ別の Claude のモデルにするには、`"hierarchical_overview": {"model": "claude-sonnet-5-6"}` のように、工程ごとに `model` を書きます。
- Claude の契約に付く API クレジットを使うには、[クレジットの説明](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)に沿って Claude Console の organization と紐付け、その organization の API キーを使います。残高が尽きると、分析は途中で止まります。
- 意見の抽出で Claude が安全上の理由で応答しなかった回答は、その回答だけを除いて分析を続けます。除いた件数と回答 ID は、分析のログに出ます。ほかの工程（ラベル・要約と、任意の `opinion_classification`・`opinion_stance` など）で応答しなかった時は、分析が止まります。
- 1 回の応答は、思考の分も含めて 16,000 トークンまでです。`llm_grouping.use_all_arguments` を `true` にすると、意見の件数が多い時に割り当ての応答が途中で切れ、分析が止まります。その時は `false`（既定）に戻し、件数を分けて割り当ててください。
- 環境変数 `ANTHROPIC_BASE_URL` を設定していると、回答はその接続先に送られます。

## 10. output validation の位置づけ

`hierarchical_result.json` などの **出力 artifact の厳密検証** は、current `analysis-core` では runtime の success 条件にはしていません。ここは end-user CLI を重くするより、schema test / e2e / viewer 側の利用で担保する寄りにしてあります。

つまり CLI の preflight は `config` と `input` の fail-fast に集中し、post-run artifact validation は主に **developer/test concern** として扱います。

## 11. 結果の可視化

結果JSONは Matplotlib 等で可視化できます：

```python
import json
import matplotlib.pyplot as plt

with open('outputs/config/hierarchical_result.json', encoding='utf-8') as f:
    data = json.load(f)

# クラスターごとの意見数を棒グラフで表示（意見数は value に入っている）
clusters = [c for c in data['clusters'] if c['level'] == 1]
labels = [c['label'][:20] + '...' if len(c['label']) > 20 else c['label'] for c in clusters]
counts = [c['value'] for c in clusters]

plt.figure(figsize=(10, 6))
plt.barh(labels, counts)
plt.xlabel('意見数')
plt.title('クラスター別意見数')
plt.tight_layout()
plt.savefig('cluster_chart.png')
plt.show()
```

---

詳細なAPIドキュメントは packages/analysis-core/README.md を参照してください。
