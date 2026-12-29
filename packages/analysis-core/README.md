# kouchou-ai-analysis-core

広聴AIの分析パイプラインコアライブラリ。

## 概要

このパッケージは、コメントデータを分析し、クラスタリングと要約を行うパイプラインを提供します。

## 必要条件

- Python 3.12以上

## インストール

```bash
pip install 'kouchou-ai-analysis-core[embeddings,clustering]'
```

Geminiサポートを含める場合:
```bash
pip install 'kouchou-ai-analysis-core[gemini,embeddings,clustering]'
```

軽量な base install だけ欲しい場合:
```bash
pip install kouchou-ai-analysis-core
```

この場合でも `import analysis_core` や dry-run はできますが、local embedding や hierarchical clustering を実行するには対応する extras が必要です。

## 使用方法

詳細なチュートリアルは以下を参照してください：
- [CLIクイックスタート](../../docs/user-guide/cli-quickstart.md) - コマンドラインからの利用
- [インポート方法](../../docs/user-guide/import-quickstart.md) - Python スクリプトからの利用

### CLI

```bash
kouchou-analyze --config config.json
```

CLI の canonical output は `hierarchical_result.json` です。既定ではローカル確認用の補助 HTML として `report.html` も生成しますが、これは保存・配信の対象ではありません。

### ライブラリとして

```python
from analysis_core import PipelineOrchestrator, PipelineConfig

config = PipelineConfig.from_json("config.json")
orchestrator = PipelineOrchestrator.from_dict(config.to_dict())
result = orchestrator.run_default()
```

`run_default()` が分析を実行する入口です。以前の `run()`（工程の関数を直接呼ぶ旧経路）は削除しました。`run()` を呼んでいた場合は `run_default()` に置き換えてください。

### レポート本文の翻訳（多言語表示）

分析が終わった `hierarchical_result.json` の本文を LLM で他言語に翻訳し、`translations` に書き込みます。public-viewer の言語切替（日本語 / English / 한국어）は、表示言語の訳がこのフィールドにあれば本文を差し替え、無ければ元の言語のまま表示します。パイプラインの一部ではなく、分析後に必要な言語だけ追加する後処理です。

```bash
# 意見グループ名・説明・概要・問い・イントロを英語と韓国語に翻訳して上書き
kouchou-translate --result outputs/<name>/hierarchical_result.json --languages en,ko

# 元を残して別ファイルへ書き出す / 対象件数だけ確認する
kouchou-translate --result outputs/<name>/hierarchical_result.json --languages en --output translated.json
kouchou-translate --result outputs/<name>/hierarchical_result.json --languages en --dry-run
```

`python -m analysis_core.translate` でも同じです。プロバイダーとモデルは結果 JSON の `config.provider` / `config.model` を既定にし、`--provider` `--model` `--local-llm-address` で上書きできます（`provider=local` なら Ollama などの OpenAI 互換 API）。API キーはサーバーの環境変数（`OPENAI_API_KEY` など）を使います。結果 JSON の `config` に残った `user_api_key` は読まず、書き戻すときに `config` から取り除きます。

- 既定で翻訳するのは意見グループ（label / takeaway）、`overview`、`config.question`、`config.intro` です。意見本文は件数が多く費用がかさむため、`--include-arguments` を付けたときだけ翻訳します。意見本文の訳が無い言語では、散布図のホバーや階層リストの意見は元の言語で表示されます。
- 1リクエストに `--batch-size`（既定 10）件をまとめて送り、`--workers`（既定 2）で並列にします。欠けた項目は 1 件ずつ再送し、それでも失敗した項目があれば id と失敗種別だけを示して終了し、ファイルは書き換えません。
- 既に他の言語の訳があればそのまま残し、同じ言語は上書きします。各言語の `meta` に使ったモデルと生成日時を記録します。
- `--result` を上書きするときは、同じディレクトリの `translations.json` にも訳を残します。集計（管理画面で意見グループ名・タイトルを編集した後の再集計や、CLI の再実行）は `hierarchical_result.json` を作り直しますが、訳は `translations.json` から読み直されるので消えません。ただし、原文（意見グループ名・説明・概要・問い・イントロ・意見）が変わった項目の訳は、古い訳を出さないよう落とします（その項目は元の言語で表示されます）。編集した項目も訳したいときは、もう一度実行してください。`--output` で別ファイルに書き出すときは `translations.json` を作りません。
- 書き込みは一時ファイルから差し替えるので、公開中のレポートが書きかけのファイルを読むことはありません。翻訳の間に結果が作り直された（編集・再集計があった）ときや、分析・再集計の実行中（`hierarchical_status.json` が running）のときは、何も書き換えずにエラーで終了します。もう一度実行してください。
- 管理画面（API）でストレージ（Azure Blob など）を使って運用しているレポートでは、サーバー上で翻訳しただけではストレージの版は変わりません。ストレージに上がるのは次の再集計などで同期されたときで、それまでにサーバーが再起動すると、ストレージの版（訳の無い版）に戻ります。
- 翻訳の品質は確認してください。意見グループ名は短い見出しとして訳すよう指示していますが、固有名詞や専門用語の訳語は元の言語で確認するのが安全です。

`translations` の形:

```json
{
  "en": {
    "clusters": {"1": {"label": "Transport", "takeaway": "..."}},
    "overview": "...",
    "question": "...",
    "intro": "...",
    "arguments": {"A1_0": "..."},
    "meta": {"provider": "openai", "model": "gpt-4o-mini", "generated_at": "..."}
  }
}
```

### 争点の候補を探す（試作）

分析が終わった `hierarchical_result.json` から、参加者の賛否が割れている点を探します。

```bash
# 対象の件数と、LLM の呼び出し回数の上限だけ確認する（LLM を呼ばない）
kouchou-cruxes --result outputs/<name>/hierarchical_result.json --dry-run

# 結果 JSON と同じ場所に cruxes.md と cruxes.json を書き出す（結果 JSON は書き換えない）
kouchou-cruxes --result outputs/<name>/hierarchical_result.json
```

`python -m analysis_core.cruxes` でも同じです。プロバイダー・モデル・API キーの扱いは `kouchou-translate` と同じです。

1. 上位の意見グループごとと、全体から、賛否が割れる文の候補を作ります。立場ごとに別のグループへ分かれた対立は、グループの中だけを見ても見つからないためです。
2. 例に挙がった人の意見を読み直し、賛成と反対の両方がいる文だけを残します。
3. 残った文について、全員の立場を 2 回読み取ります。2 回とも同じだった人だけを、賛成か反対に数えます。
4. 賛成側と反対側の意見を組にして（争点ごとに最大 30 組、`--max-pairs`）、1 人が両方を支持できるかを確かめ、両立しない組を根拠として示します。`--separate-compatible` を付けると、両立しない組が半分に届かない文を争点から外します。ただし、賛否の理由が別々なだけの本物の対立も外れるので、既定では外しません。

書き出すファイルは 2 つです。

- `cruxes.md`：人が確認するための一覧。争点ごとの人数、意見グループごとの内訳、根拠にした意見の例が入ります。
- `cruxes.json`：全員分の立場と、根拠にした意見。

使う時の注意：

- 人数は「書いた意見から立場が読み取れた人」の数です。聞けば賛成・反対する人の割合ではありません。
- 参加者は `comment-id` で数えます。同じ人が何件も投稿していれば、その件数だけ数えます。
- 呼び出し回数は、参加者の数と候補の数に比例します。先に `--dry-run` で確かめてください。
- 少数の側が `--min-side`（既定 2 人）に届かない文は、争点に含めず、別に並べます。届いていても、少ない側が 2 割未満なら「一方に大きく偏っています」と示します。
- 立場の読み取りは間違えることがあります。公開する前に、根拠の意見を確かめてください。

## プラグインシステム

analysis-core は拡張可能なプラグインアーキテクチャを採用しています。

### カスタムプラグインの作成

```python
from analysis_core.plugin import step_plugin, StepContext, StepInputs, StepOutputs

@step_plugin(
    id="mycompany.custom_step",
    version="1.0.0",
    inputs=["arguments"],
    outputs=["custom_result"],
)
def custom_step(ctx: StepContext, inputs: StepInputs, config: dict) -> StepOutputs:
    # カスタム処理
    output_path = ctx.output_dir / "custom_result.csv"
    return StepOutputs(artifacts={"custom_result": output_path})
```

### 外部プラグインの配置

```
plugins/analysis/
└── my-plugin/
    ├── manifest.yaml
    └── plugin.py
```

詳細は [プラグイン開発ガイド](../../docs/development/plugin-guide.md) を参照してください。

## 開発

```bash
# 依存関係のインストール
pip install -e ".[dev,embeddings,clustering]"

# テストの実行
pytest

# リンターの実行
ruff check .
```

## ライセンス

広聴AI本体と同じ **GNU Affero General Public License v3 (AGPL-3.0)** です。
ライセンス全文は [LICENSE](LICENSE) を参照してください。

以前のREADMEとパッケージメタデータ（PyPI 0.1.0 / 0.1.2を含む）のMIT表記は誤りです。
`analysis-core` の独立パッケージ化は、ライセンスをMITへ変更するものではありません。
