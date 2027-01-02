# 公開用レポート結果（public_result.json）

分析の出力ディレクトリ（`outputs/<dataset>/`）には、結果の JSON が 2 つ並びます。

| ファイル | 役割 | 誰が読むか | 契約 |
|---|---|---|---|
| `hierarchical_result.json` | **分析の全部入り**。設定（`config`）を含めて再分析・複製・管理画面の編集に必要なものを持つ | analysis-core の後続ステップ、API の複製・再実行、管理画面 | 内部形式。公開契約ではない |
| `public_result.json` | **公開用**。`hierarchical_result.json` から公開してよい項目だけを **ホワイトリスト** で写したもの | 公開 API、静的書き出し、公開ビューア、外部ツール | **公開契約**（このページ） |

公開 API・静的書き出し・ビューア・外部のツールが依存してよいのは `public_result.json` です。`hierarchical_result.json` の形は、再分析や管理機能の都合で変わることがあります。

## なぜ分けるか

`hierarchical_result.json` は分析・表示・説明のすべてを 1 ファイルで背負ってきました。集計ステップが設定を丸ごと書き出し、公開 API と静的書き出しがそのファイルをそのまま配布するため、設定に秘密が入ると公開ページに出ます。管理画面で入力した API キーの漏洩（[GHSA-xr6j-6w48-xh62](../self-hosting/security/user-api-key-leak-2026-10.md)）はこの構造で起きました。

修正後の集計は非公開のキーを **ブラックリスト** で除いています（`_public_config`）。ただし新しいステップや設定項目が増えると、明示的に除かない限りそのまま公開側に出ます。`public_result.json` は逆向きで、**ここに書いたキーしか含めません**。新しい項目を公開したいときは `analysis_core/public_result.py` とこのページの両方を更新します。

同じ理由で、意見ごとに属性を足すステップ（意見の分類ラベル、賛否・新規性スコアなど）は `arguments[].attributes` に書きます。`attributes` の中身はホワイトリストの対象外（自由形式）なので、属性を増やすたびに契約を変える必要はありません。

## いつ作られるか

`public_result.json` は `hierarchical_result.json` を書く（作り直す）たびに、同じ内容から作り直されます。`analysis_core.public_result.write_result_files()` が両方を一時ファイルに書いてから差し替えます。

- 集計ステップ（`analysis.hierarchical_aggregation`）
- レイアウト生成ステップ（`analysis.hierarchical_layout_generation`。`layouts` を書き足す）
- 翻訳 CLI（`kouchou-translate --result ...` で結果ファイルを上書きするとき）

管理画面でのラベル編集や再実行は集計をやり直すので、そこでも作り直されます。

古いレポート（この仕組みより前に作られたもの）には `public_result.json` がありません。パイプラインは「集計の出力が欠けている」と判定して次の実行時に集計をやり直し、ファイルを作ります。読む側で必要なら `build_public_result(hierarchical_result)` で同じ内容をその場で作れます。

## 公開 API が返すもの

公開 API の `GET /reports/{slug}` は、この契約の形を返します。

1. 正本の `hierarchical_result.json` から、`build_public_result()` で毎回作る（`public_result.json` の無い古いレポートも同じ）
2. 返す前に、レポートの公開範囲 `visibility` と、可視化設定があれば `visualizationConfig` を足す

隣の `public_result.json`（写し）は読みません。写しが正本と食い違っていないことを確かめる手段が無いためです。2 つは同時に書かれますが、ストレージからファイル単位で復元・同期されると、古い写しの方が新しい更新日時を持つことがあります。正本から作れば、たとえば後から `hide_original_comments_where` に足した属性の列が古い写しから漏れることはありません。読む量は従来（正本をそのまま返していたとき）と同じです。正本が無く写しだけがある場合は、従来どおり「レポートが無い」（404）として扱います。

写しは、正本を持たない配信先（第 3 段の分割読み込みや静的書き出し）に渡すためのものです。写しを直接配るようになったら、正本との食い違いを検出する手段（書き出し時の指紋など）をあわせて入れます。

ホワイトリストにない項目（再分析用の設定、実行状態、`hide_original_comments_where` に指定した属性の列など）は返しません。公開ビューアと静的書き出し（ビルド時に公開 API から取得する）はこの応答を読みます。管理画面の JSON ダウンロード（`/admin/reports/{slug}/json`）は従来どおり `hierarchical_result.json` を返します。

## 形（schema_version 2）

```json
{
  "schema_version": 2,
  "arguments": [ { "arg_id": "A1_0", "argument": "…", "comment_id": "c1", "comment_ids": ["c1", "c2"], "x": 0.1, "y": 0.2, "p": 0,
                   "cluster_ids": ["0", "1_0", "2_3"], "attributes": { "age": "20代" }, "url": "https://…" } ],
  "clusters":  [ { "level": 1, "id": "1_0", "label": "…", "takeaway": "…", "value": 120, "parent": "0",
                   "density_rank_percentile": 0.2 } ],
  "comments":  { "c1": { "comment": "元コメント本文" } },
  "propertyMap": { "age": { "A1_0": "20代" } },
  "translations": { "en": { "overview": "…", "question": "…", "intro": "…", "clusters": { "1_0": { "label": "…", "takeaway": "…" } } } },
  "overview": "…",
  "comment_num": 1234,
  "generator": { "name": "kouchou-ai-analysis-core", "version": "0.3.0", "generated_at": "2026-12-19T03:04:05+00:00" },
  "config": { "...": "下の表" },
  "layouts": { "embedding_umap": { "kind": "point_layout", "points": { "A1_0": { "x": 0.1, "y": 0.2 } }, "meta": {} } },
  "default_layout_id": "embedding_umap"
}
```

| キー | 型 | 説明 |
|---|---|---|
| `schema_version` | int | この契約の版。互換性を壊す変更のときだけ上がる |
| `arguments[]` | object | 意見。`arg_id` / `argument` / `comment_id` / `comment_ids` / `x` / `y` / `p` / `cluster_ids` / `attributes` / `url` のみ。`attributes` は自由形式（元データの `attribute_*` 列と、意見ごとの分類・スコア）。`url` はホスト名のある http / https の URL だけを入れ、それ以外は `null` にする（`report.html` の出典リンクと同じ判定） |
| `clusters[]` | object | クラスタ。`level` / `id` / `label` / `takeaway` / `value` / `parent` / `density_rank_percentile` のみ |
| `comments` | object | 出典ID → `{ "comment": 本文 }`。元コメントの公開設定（`config.enable_original_comments`）が `true` のとき、公開意見から参照される本文を入れる。それ以外は `{}` |
| `propertyMap` | object | 属性名 → （`arg_id` → 値）。`hierarchical_aggregation.hide_original_comments_where` に指定した属性は列ごと含めない |
| `translations` | object | 言語コード → 訳。各言語の `overview` / `question` / `intro` / `clusters` / `arguments` は省略可能。生成に使ったモデル等の `meta` は含めない |
| `overview` | string | 全体概要 |
| `comment_num` | int | 入力コメント数。正本に整数で入っているときだけ含める。旧形式のレポートには無く、公開ビューアはその場合コメント数を表示しない |
| `generator` | object | 省略可能。結果を書いたプログラムの `name` / `version` と、集計が結果を書いた時刻 `generated_at`（UTC・タイムゾーン付き）。文字列の値だけを写す。この記録より前に作ったレポートには無い |
| `config` | object | 表示に使う設定だけ（下の表） |
| `layouts` | object | 省略可能。レイアウト名 → `{ kind, points, meta }`。レイアウト生成ステップを実行したときだけ |
| `default_layout_id` | string | 省略可能。`layouts` の既定 |
| `opposition_axes[]` | object | 省略可能。レポート作成者が添付した、話題ごとの対立軸と意見の採点 |

### 対立軸ビューの入力

各軸は `id`, `cluster_id`, `name`, `left_pole`, `right_pole`, `scores` を持ちます。`scores` は同じクラスタの `arg_id` をキーに、立場を 1～6 の整数、該当なしを `null` で表します。キーがない意見は未採点です。任意の `agreements` / `conflicts` は論点の短い見出しの配列です。公開用の生成処理は軸とクラスタ・意見の対応を確かめ、これらの項目を写します。

可視化カタログの計算済み結果は、計算に使ったレポートと組み合わせて添付します。CLI はクラスタのラベル・件数と採点された意見の所属を確認し、新規ファイルに書き出します。

1. 既存の Web レポートに追加する場合は、そのレポートの正本 `hierarchical_result.json` を入力に使います。公開用 JSON を直接読むビューアで試す場合は、代わりに `public_result.json` を入力にできます。`divcon-result.json` は可視化カタログの `scripts/build_divcon.py` が出力する計算済み結果です。

   ```bash
   python3 scripts/attach_opposition_axes.py hierarchical_result.json divcon-result.json --out report-with-axes.json
   ```

2. 軸名・両極・合意可能性の見出しが公開できる内容か確認します。Web レポートでは元の正本を保管したうえで、出力を同じレポートの `hierarchical_result.json` として配置します。公開 API は正本から応答を生成します。公開用 JSON を直接読むビューアでは、出力を公開用の入力に指定します。
   異なる未記録状態を混同しないため、カタログに「該当なし」の意見IDがなく、同じ軸に「未採点」も含まれる場合は添付を中止します。
3. レポートに可視化設定（`visualization_config.json`）を保存済みの場合は、既存の `enabled_charts`（または `enabledCharts`）に `opposition` を追加します。管理画面の「可視化設定」で「対立軸ビュー」にチェックを入れて保存しても追加できます。レポートを開き、「対立」か「この話題の対立を見る」から、想定したクラスタと軸が表示されることを確認します。

動作確認には、可視化カタログの[チームみらい 2025 の公開用レポート](https://github.com/nishio/broadlistening-visualizations/blob/6da2edc5f74ba4a8c8fb6f873b9b9d9e2800b7f8/docs/data/team-mirai-2025/public_result.json)と[同じレポートの計算済み 4 クラスタ・12 軸](https://github.com/nishio/broadlistening-visualizations/blob/6da2edc5f74ba4a8c8fb6f873b9b9d9e2800b7f8/docs/divcon/team-mirai-2025.json)を使えます。再クラスタリングなどで所属が変わった場合は、新しいレポートから軸を計算し直して添付します。

### `config` に入るもの

公開ビューアが「問い・イントロ・使ったモデル・分析手順」の表示に使う項目だけです。

| キー | 用途 |
|---|---|
| `question`, `intro` | レポートの問いと、件数・モデルを添えた説明文 |
| `model`, `provider`, `is_embedded_at_local`, `analysis_mode` | モデル名の表示、レイアウトの既定。`analysis_mode` が `llm_grouping` のレポートでは、クラスタの `density_rank_percentile` が密度ではなく件数の順位なので、「濃い意見」の絞り込みを出しません |
| `enable_source_link`, `enable_original_comments` | 出典リンク・元コメント表示の有無 |
| `plan[]` | 各ステップの `step` / `run` / `reason` |
| `extraction` | `workers` / `limit` / `properties` / `categories` / `category_batch_size` / `source_code` / `prompt` / `model` |
| `embedding` | `model` / `source_code` |
| `hierarchical_clustering` | `cluster_nums` / `source_code` |
| `hierarchical_initial_labelling`, `hierarchical_merge_labelling` | `workers` / `source_code` / `prompt` / `model` |
| `hierarchical_overview` | `source_code` / `prompt` / `model` |
| `hierarchical_aggregation`, `hierarchical_visualization` | `source_code` のみ |
| `opinion_classification` | `enabled` / `labels` |

### 入れないもの

- 秘密と内部情報：`user_api_key`、`_` 始まりのランタイムキー（サーバー内部パス）、`local_llm_address`、タイムアウト等の実行環境
- 実行状態：`status` / `start_time` / `completed_jobs` / `lock_until` / `current_job` / `current_job_started` / `previous`（これらは `hierarchical_status.json` の領分。古いレポートの `config` には混ざっていることがある）
- 内部の識別子：`name` / `input` / `output_dir`
- 「何を隠したか」と隠した属性の値：`hierarchical_aggregation.hide_original_comments_where` の中身（どの属性のどの値を隠す設定にしたか）と、指定した属性の列そのもの。
  集計はこの設定に当たるコメントの元コメント本文を `comments` から除き、指定した属性を `propertyMap` に書かない（以前の `hierarchical_result.json` には値が入っているので、`public_result.json` を作るときにも列ごと外す）。隠すのは本文だけで、当たるコメントから抽出した意見（`arguments`）は残る（[#1180](https://github.com/digitaldemocracy2030/kouchou-ai/issues/1180)）
- 表示に使っていないもの：`hierarchical_visualization.replacements`、翻訳の `meta`

## 意見と出典コメントの関係

- 出典IDは文字列で扱います。`"001"` と `"1"` は別のIDです。旧レポートの整数表記は桁を保って文字列化します。小数・指数表記は倍精度で読み、安全に表せる整数（絶対値が `2^53 - 1` 以下）の場合に受け入れます。
- `comment_id` は先頭の出典IDです。出典がないときは空文字列です。`comment_ids` は、出典が2件以上ある場合に全IDを重複なく持ちます。読込時は `comment_ids` があれば優先し、旧形式では `comment_id` から出典を復元します。
- 原文の公開設定と出典の参照は独立しています。非公開や欠落した本文があっても、出典のIDは保存します。
- `comment_num` は入力件数です。ユニークな出典ID数、意見数、意見と出典の組の数、公開された原文数はそれぞれ異なります。

## 互換性の扱い

v1 の公開JSONおよび版番号のない旧レポートでは、`comment_id` が数値の場合があります。v2 は `comment_id` を常に文字列で出力し、省略可能な `comment_ids` を追加します。読み手は v1 の単一IDも扱えます。旧データから新たに公開JSONを生成する場合は v2 を出力します。

- **省略可能なキーを足す**のは互換な変更で、`schema_version` は上げません。読む側は知らないキーを無視してください
- **キーを消す・意味や型を変える**ときは `schema_version` を上げ、読む側（公開 API、ビューア、静的書き出し）を同時に更新します
- `arguments[].attributes` の中身はこの契約の対象外です。属性を足すステップは自由に増やせます
- 一番上の `experimental` は、[ブラウザ版](https://github.com/digitaldemocracy2030/kouchou-ai-serverless)などが試している項目の置き場です。この契約の対象外で、`build_public_result()` は写しません。このキーを別の用途に使わないでください
- 既存の項目の意味や構造を変える実験には `experimental` を使わず、`arguments` と `clusters` を一番上に持たない別の形式にしてください。`"experimental": true` のような旗だけでは、旗を知らない読み手が意味の変わった値を普通のレポートとして読みます。書き方の例は[ブラウザ版の README](https://github.com/digitaldemocracy2030/kouchou-ai-serverless#開発) にあります
- 公開 API は配信時に `visibility`（公開範囲）を付けます。可視化設定（`visualization_config.json`）は別ファイルで、この artifact には含みません

## 検査

`apps/api/scripts/check_report_secret_leak.py --report-dir <dir>` は `hierarchical_result.json` と並んで `public_result.json` も秘密の混入を確認します。`scrub_report_secrets.py` は既存レポートの両方から非公開キーを取り除きます。

## 今後

この仕組みは段階的に入れています（Issue [#1178](https://github.com/digitaldemocracy2030/kouchou-ai/issues/1178)）。

1. **書く**（済み）：集計・レイアウト生成・翻訳が `public_result.json` を書く。契約を宣言する
2. **読む**（済み）：公開 API が契約の形（正本から `build_public_result()` で作ったもの）を返し、ビューアの型を契約に合わせる
3. **分ける**：意見全件を 1 回で画面に渡す経路を分割読み込みにし、静的書き出しでも HTML の隣に JSON を置く。写しを直接配るので、正本との食い違いを検出する手段もここで入れる

`hierarchical_result.json` の各項目の説明は [プラグイン出力データ構造](plugin-output-data-structures.md) を参照してください。
