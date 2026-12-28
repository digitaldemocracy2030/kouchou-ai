# 入力プラグインと分析プラグインの出力データ構造

このドキュメントは、**入力プラグインが生成するCSV**と、**analysis-core の各分析ステップが出力するアーティファクト**の構造を整理したものです。
データ連携やカスタムプラグイン作成時の参照用に使ってください。

## 共通ルール

- 入力CSVは `inputs/{ファイル名}.csv` に保存されます。
- 分析ステップの出力は `outputs/{dataset}/` 配下に生成されます。
- CSVはヘッダー付き・UTF-8を前提にしています。
- IDは基本的に文字列として扱います（`comment-id`, `arg-id`, `cluster-level-*-id` など）。

---

## 入力プラグインの出力（`inputs/*.csv`）

入力プラグインの `fetch_data()` は `polars.DataFrame` を返し、`save_to_csv()` により `inputs/{name}.csv` として保存されます。

### 必須カラム（実運用で必ず必要）

| カラム名 | 型 | 説明 |
|---|---|---|
| `comment-id` | string | コメントの一意ID（文字列推奨） |
| `comment-body` | string | コメント本文 |

#### `comment-id` が無い場合の扱い

運用経路によって自動生成の有無が異なります。

- **WebUIのCSVアップロード**: フロント側で `id` / `comment-id` が無い場合に自動採番され、最終的に `comment-id` として保存されます。あわせて文字コードを検出して UTF-8 に変換するため、ExcelのShift_JIS（SJIS）CSVも読み込み可能です。
- **スプレッドシート取り込み**: サーバー側で `comment-id` が無い場合に `id-1`, `id-2` のように自動生成されます。
- **入力プラグイン / 直接CSV投入 / CLI**: 自動生成はされないため、**`comment-id` を必ず含めてください**。

### オプションカラム

| カラム名 | 型 | 説明 |
|---|---|---|
| `source` | string | 入力元の名称（例: `YouTube`, `Twitter`） |
| `url` | string | 元コメントへのURL（`enable_source_link` 有効時に使用） |

### 任意属性カラム

`attribute_` プレフィックスを付けると追加属性として扱われます。
これらは `hierarchical_result.json` の `arguments[].attributes` に引き継がれます。

例:

```csv
comment-id,comment-body,source,url,attribute_author,attribute_like_count
c1,公園に新しい遊具がほしいです,アンケート,,山田太郎,12
c2,駅前の駐輪場を増やしてください,Twitter,https://...,@user,5
```

---

## 分析プラグイン（analysis-core）の出力

analysis-core の標準ワークフローは、次のステップでファイルを生成します。
各ステップは **ファイルベースのアーティファクト**を出力します。

### 出力サマリ（標準ステップ）

| プラグインID | 主な出力 | 形式 |
|---|---|---|
| `analysis.extraction` | `args.csv`, `relations.csv` | CSV |
| `analysis.opinion_classification`（任意） | `opinion_classifications.csv`, `opinion_classification_summary.json` | CSV / JSON |
| `analysis.opinion_stance`（任意） | `opinion_stances.csv`, `opinion_stance_summary.json` | CSV / JSON |
| `analysis.embedding` | `embeddings.pkl` | pickle |
| `analysis.opinion_novelty`（任意） | `opinion_novelty.csv`, `opinion_novelty_summary.json` | CSV / JSON |
| `analysis.hierarchical_clustering` | `hierarchical_clusters.csv` | CSV |
| `analysis.hierarchical_initial_labelling` | `hierarchical_initial_labels.csv` | CSV |
| `analysis.hierarchical_merge_labelling` | `hierarchical_merge_labels.csv` | CSV |
| `analysis.hierarchical_overview` | `hierarchical_overview.txt` | text |
| `analysis.hierarchical_aggregation` | `hierarchical_result.json`, `public_result.json` | JSON |
| `analysis.hierarchical_visualization` | HTML/静的レポート | directory |

---

### 1) `analysis.extraction`

**出力1: `args.csv`**

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 抽出意見のID（`A{comment-id}_{index}` 形式） |
| `argument` | string | 抽出された意見本文 |

**出力2: `relations.csv`**

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 抽出意見ID |
| `comment-id` | string | 元コメントID |

`relations.csv` は **コメントと意見の対応表**です。1つのコメントから複数意見が抽出されるため、1対多になります。別々のコメントから同じ文面の意見が抽出されても、コメントごとに別の `arg-id` を付けます（意見1件は常に1つのコメントに対応し、`arguments[].attributes` / `url` がそのコメントのものになる）。

> 注: 追加の属性や分類結果を `args.csv` に付与したい場合は、
> カスタムステップで `args.csv` を拡張してから `analysis.hierarchical_aggregation` に渡してください。

---

### 1b) `analysis.opinion_classification`（任意）

`opinion_classification.enabled = true` のときだけ実行されます。意見ごとに独立した yes/no ラベルをLLMで付けます。定義と注意点は [意見の分類ラベル](opinion-classification.md) を参照してください。

**出力1: `opinion_classifications.csv`**

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 意見ID |
| `hate_or_insult` | string | `yes` / `no`（侮辱・ヘイト表現） |
| `policy_proposal` | string | `yes` / `no`（政策・制度への提案） |

**出力2: `opinion_classification_summary.json`**

ラベルごとの件数と比率（分母は分類した意見数）、使用した provider / model、注意書き。

`hierarchical_aggregation` はこのCSVが存在すると、`hierarchical_result.json` の `arguments[].attributes` にラベル列を追加します（元コメントの `attribute_*` と同じ場所）。

---

### 1c) `analysis.opinion_stance`（任意）/ `analysis.opinion_novelty`（任意）

`opinion_stance.enabled = true` / `opinion_novelty.enabled = true` のときだけ実行されます。意見ごとに数値のスコアを付けます。定義と注意点は [意見ごとのスコア](opinion-scores.md) を参照してください。

**`opinion_stances.csv`**（`opinion_stance`、`extraction` の後）

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 意見ID |
| `stance_score` | float | 対象（`target`、省略時は `question`）への賛否 -1.0〜+1.0。判定不能は空欄 |

**`opinion_novelty.csv`**（`opinion_novelty`、`embedding` の後）

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 意見ID |
| `novelty_score` | float | 他の意見からの遠さの順位 0.0〜1.0（高いほど遠い） |

それぞれ `opinion_stance_summary.json` / `opinion_novelty_summary.json` に件数（`total`）と注意書き（`note`）を残します。`opinion_stance_summary.json` には平均（`mean`）と 5 区間の件数（`distribution`）を、`opinion_novelty_summary.json` には計算方法（`method`・`params`）と生の値の範囲（`raw_value`）を残します。`hierarchical_aggregation` は有効なステップの CSV を `arguments[].attributes` に **数値** で追加します（空欄の意見には追加しません）。

---

### 2) `analysis.embedding`

**出力: `embeddings.pkl`**

- Pythonのpickle形式
- **list[dict]** として保存
- 各要素は `{ "arg-id": str, "embedding": numpy.ndarray }`（`embedding` は 1 次元・float32 の numpy 配列）

例（概念）:

```python
import numpy as np

[
  {"arg-id": "A1_0", "embedding": np.array([0.12, -0.01, ...], dtype=np.float32)},
  {"arg-id": "A2_0", "embedding": np.array([0.08, 0.03, ...], dtype=np.float32)},
]
```

古いレポートの `embeddings.pkl`（`--reuse-from`・複製・ストレージ同期で残ったもの）は、別の形式のことがあります。

- `embedding` が Python の `list[float]` の `list[dict]`
- `arg-id` を持たない `list[dict]`（行の順序で `args.csv` と対応）
- pandas DataFrame（`embedding` 列）。v2.0.0〜v4.0.0 が書いた形式で、読むには pandas が要ります（analysis-core と API の依存には入っていません）。analysis-core は、この形式の `embeddings.pkl` を読むステップ（クラスタリング・LLM grouping）を実行するときに、embedding ステップを再実行して今の形式で作り直します

読む側の注意:

- `list[dict]` の形式なら、`embedding` が ndarray でも list でも、`np.asarray([item["embedding"] for item in records], dtype=np.float32)` で同じ 2 次元配列にそろえられます
- `embedding` は list ではないので、`+` は連結ではなく要素ごとの和になります。`array_a == array_b` は要素ごとの真偽値の配列を返し、その結果をそのまま `if` の条件に使うと例外（`ValueError`）になります。配列全体が等しいかは `np.array_equal(array_a, array_b)` で比べてください
- JSON に書き出すときは `.tolist()` で list にしてください（ndarray のままでは `json.dumps` が `TypeError` になります）。float32 由来の誤差で、`0.1` が `0.10000000149011612` のように出ます

---

### 3) `analysis.hierarchical_clustering`

**出力: `hierarchical_clusters.csv`**

| カラム名 | 型 | 説明 |
|---|---|---|
| `arg-id` | string | 意見ID |
| `argument` | string | 意見本文 |
| `x` | float | UMAPでのX座標 |
| `y` | float | UMAPでのY座標 |
| `cluster-level-{n}-id` | string | 階層クラスタID（例: `1_3`） |

`cluster_nums` の設定に応じて `cluster-level-1-id`, `cluster-level-2-id` ... が増えます。

---

### 4) `analysis.hierarchical_initial_labelling`

**出力: `hierarchical_initial_labels.csv`**

`hierarchical_clusters.csv` に **最下層クラスタのラベル列**を追加したものです。

- 追加される列名は `cluster-level-{max}-label` / `cluster-level-{max}-description`
- `{max}` は最も細かいクラスタレベル

---

### 5) `analysis.hierarchical_merge_labelling`

**出力: `hierarchical_merge_labels.csv`**

クラスタを行形式に変換したラベル一覧です。

| カラム名 | 型 | 説明 |
|---|---|---|
| `level` | int | 階層レベル（1..） |
| `id` | string | クラスタID |
| `label` | string | ラベル |
| `description` | string | 説明文 |
| `value` | int | クラスタ内の意見数 |
| `parent` | string | 親クラスタID（level=1は `0`） |
| `density` | float | 密度スコア |
| `density_rank` | int | 密度順位 |
| `density_rank_percentile` | float | 密度の順位パーセンタイル |

---

### 6) `analysis.hierarchical_overview`

**出力: `hierarchical_overview.txt`**

- 全体概要のテキスト
- 現状は **level=1クラスタ**を対象に生成

---

### 7) `analysis.hierarchical_aggregation`

**出力1: `hierarchical_result.json`**（分析の全部入り。再分析・複製・管理画面が使う）

**出力2: `public_result.json`**（公開用。`hierarchical_result.json` から公開してよい項目だけをホワイトリストで写したもの。公開 API・静的書き出し・ビューアが依存してよい契約はこちら。項目と互換性の扱いは [公開用レポート結果（public_result.json）](public-result.md) を参照）

`hierarchical_result.json` を書き換えるステップ（レイアウト生成、翻訳）は `public_result.json` も同時に作り直します。以下は `hierarchical_result.json` の説明です。

主要フィールド：

- `arguments`: 意見一覧
- `clusters`: クラスタ一覧
- `comment_num`: 元コメント数
- `comments`: 元コメント本文（`comment-id` → `{ "comment": 本文 }`）。`config.enable_original_comments = true` のときだけ入り、既定では空。意見に紐づいたコメントだけを含み、`hide_original_comments_where` で非公開にした属性値を持つコメントは除く（そのコメントから抽出した意見は `arguments` に残る）
- `overview`: 概要文
- `propertyMap`: 属性マップ（必要な場合のみ）。`hide_original_comments_where` に指定した列は載せない
- `translations`: 翻訳データ（`kouchou-translate` で後から追加。言語コードごとに `clusters` / `overview` / `question` / `intro` / `arguments` の訳。形は `packages/analysis-core/README.md` を参照）
- `config`: 実行時設定
- `generator`: 書いたプログラムと時刻。`name`（`kouchou-ai-analysis-core`）・`version`（analysis-core の版）・`generated_at`（集計が結果を書いた時刻。UTC・タイムゾーン付き）。ラベル編集などで集計をやり直すと更新され、レイアウト生成や翻訳での書き足しでは変わらない。この記録より前に作ったレポートには無い

`arguments` の構造（抜粋）:

```json
{
  "arg_id": "A1_0",
  "argument": "意見本文",
  "comment_id": "1",
  "x": 0.123,
  "y": -0.456,
  "p": 0,
  "cluster_ids": ["0", "1_3", "2_7"],
  "attributes": {"author": "山田太郎"},
  "url": "https://..."
}
```

`attributes` には、入力CSVの `attribute_*` 列に加えて、`opinion_classification` を有効にした場合はラベル列（`"hate_or_insult": "no"`, `"policy_proposal": "yes"`）、`opinion_stance` / `opinion_novelty` を有効にした場合は数値のスコア（`"stance_score": -0.5`, `"novelty_score": 0.93`）が入ります。

`clusters` の構造（抜粋）:

```json
{
  "level": 1,
  "id": "1_3",
  "label": "交通",
  "takeaway": "交通に関する意見",
  "value": 42,
  "parent": "0",
  "density_rank_percentile": 0.83
}
```

> 注: `propertyMap` を使う場合は、`args.csv` に該当カラムが存在する必要があります。
> 存在しない場合は `hierarchical_aggregation` がエラーになります。

**追加出力（条件付き）: `final_result_with_comments.csv`**

`config.is_pubcom = true` の場合、以下のCSVが生成されます。

> 注: **このCSVのみ** `arg_id` / `category_id` のように snake_case に変換されます（他のCSVは基本的に `arg-id` などの kebab-case）。  
> 元データ（`args.csv`, `hierarchical_clusters.csv`）は kebab-case のままです。

> 注: 表計算ソフトで開いたときに数式として扱われないよう、文字列のカラムで `=` `+` `-` `@` タブ CR 改行と全角の `＝` `＋` `－` `＠` で始まる値は、先頭に `'` を付けて書き出します（OWASP「CSV Injection」の一覧。例: `=HYPERLINK(...)` → `'=HYPERLINK(...)`、`- 駐輪場を増やして` → `'- 駐輪場を増やして`、`@市役所 ご検討を` → `'@市役所 ご検討を`、`-5度の寒さ` → `'-5度の寒さ`、`＝は等号` → `'＝は等号`）。  
> ただの数（`-1`・`+81`・`-0.5`・`-1.`・`-.5`・`-1e-05`）と、記号だけの値（無回答の `-`・`－`・`+`・`--` など）は式になりえないので、そのまま書き出します（値全体がその形のときだけ。2 行目以降がある値は先頭に `'` を付けます）。

| カラム名 | 説明 |
|---|---|
| `comment-id` | 元コメントID |
| `original-comment` | 元コメント本文（上の注のとおり、数式の始まりの文字で始まる場合は先頭に `'` が付く） |
| `arg_id` | 意見ID |
| `argument` | 意見本文 |
| `category_id` | level=1クラスタID |
| `category` | level=1クラスタラベル |
| `source` / `url` | 入力CSVに存在する場合のみ追加 |
| `attribute_*` | 入力CSVに存在する属性カラム |

**追加出力（条件付き）: `comments_without_opinions.csv`**

`config.is_pubcom = true` の場合、意見が 1 件も結び付かなかった入力行を、入力の順にすべて書き出します。`final_result_with_comments.csv` は取り出した意見を起点に作るので、意見の無い行は出てきません。その見落としを人が確かめるためのファイルです。該当する行が無いときは、ヘッダだけのファイルになります。

| カラム名 | 説明 |
|---|---|
| `comment-id` | 元コメントID |
| `original-comment` | 元コメント本文 |
| `reason` | 意見が無い理由（下の表） |
| `source` / `url` | 入力CSVに存在する場合のみ追加 |
| `attribute_*` | 入力CSVに存在する属性カラム |

| `reason` | 意味 |
|---|---|
| `本文が空` | 本文が空か、空白だけ |
| `件数の上限により対象外` | 空でない行のうち、`extraction.limit` の件数に選ばれず、分析していない |
| `コンテンツフィルタにより除外` | プロバイダのコンテンツフィルタに止められた |
| `要確認：意見が取り出されなかった` | 上のどれでもない。質問などが落ちた場合も、本当に意見が無い場合もあるので、人が本文を読んで確かめる |

- 数式の始まりの文字で始まる値には、`final_result_with_comments.csv` と同じ規則で先頭に `'` を付けます。
- 元コメントの原文が入るので、公開物に含めないでください。
- コンテンツフィルタによる除外は、[抽出の診断ファイル](extraction-diagnostics.md)の `status=blocked` で見分けます。診断ファイルが無いまま集計をやり直すと、その行は「要確認」になります。診断ファイルを削除した後や、抽出の結果を再利用してレポートを複製したとき（診断ファイルは引き継がれません）が当たります。診断ファイルは開発者が抽出の失敗を調べるためのもので、上限で外れた行と本文が空の行は載りません。
- 書き出しに失敗したときは、`final_result_with_comments.csv` と同じく集計をエラーにします。
- Web 版では、管理画面からのダウンロードの対象にしていません。レポートの作成が終わると、サーバーのレポートディレクトリからは削除されます。外部ストレージを設定している場合は、ほかの中間ファイルと一緒にアップロードされます。

---

### 8) `analysis.hierarchical_visualization`

**出力: HTML / 静的レポート**

`REPORT={dataset} npm run build` により可視化レポートを生成します。
生成物の配置先は `report_dir` の設定に依存します（デフォルトは `../report`）。

---

## 関連ドキュメント

- `docs/development/plugin-guide.md`
- `docs/development/opinion-classification.md`
- `docs/user-guide/cli-quickstart.md`
