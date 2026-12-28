# Azure OpenAI を国内で処理する設定で使う

このページは、広聴AIの分析で使う AI（LLM）を **Azure OpenAI** にし、意見データの処理を日本国内に収めたい方（自治体に広聴AIを提案・構築する事業者など）向けの案内です。

!!! warning "DD2030 では動作確認していません"
    このページは、Microsoft の公式ドキュメントと広聴AIのコードを読んで組み立てたものです。DD2030 は、ここに書いた構成を Azure の実環境で動かしていません。
    Azure の値（提供モデル・廃止予定など）は **2026-12-28 に確認** したものです。変わりやすいので、構成を決める前に、リンク先の最新版を必ず確かめてください。

## リソースを東日本に作るだけでは足りません

Azure OpenAI では、処理の場所は、リソースのリージョンだけでなく、モデルを配置するときに選ぶ **デプロイの種別** で決まります。リソースを Japan East（東日本）に作っても、種別が Global Standard なら、意見データは国外のリージョンで処理されることがあります。

| デプロイの種別 | SKU 名 | 処理される場所 | 国内に収まるか |
| --- | --- | --- | --- |
| Global Standard | `GlobalStandard` | 任意の Azure リージョン | いいえ |
| Data Zone Standard | `DataZoneStandard` | データゾーンの中。アジア太平洋（APAC）のゾーンは複数の国にまたがる | いいえ |
| **Standard** | `Standard` | 指定した geography（Japan East なら日本）の中 | **はい** |
| Regional Provisioned | `ProvisionedManaged` | 指定した geography の中 | はい（処理能力を予約して買う方式） |

（[デプロイの種別](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types)、2026-08-12 更新版）

- 名前に Global や Data Zone が付く種別（Provisioned・Batch を含む）と、評価用の Developer は、国内に収まりません。
- Standard でも、運用上の理由で、同じ geography の中の別のリージョンで処理されることがあります。Japan East だけで処理されるとは限りません。
- 公式ドキュメントは、出発点として Global Standard を勧めています。国内で処理したい場合は、**Standard を選び直してください**。すでにあるデプロイも、種別（SKU 名）を確かめてください。
- 保存されるデータは、どの種別でも、リソースを作った geography に置かれます。不正利用の監視で人が確認するために保存されるデータも同じです（[データの扱い](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy)、2026-12-15 更新版）。その確認をする Microsoft の担当者がどこにいるかは、日本については書かれていません。

Global Standard のデプロイを作れないようにするには、組織の Azure Policy で SKU 名を制限する方法があります（上の「デプロイの種別」のページに例があります）。

## 使えるモデルと期限

Japan East の **Standard** で使えるチャットモデルは、次の 2 つだけです（[リージョン別の一覧](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability)、2026-10-19 更新版）。

| モデル（バージョン） | 段階 | 廃止予定日 | 公式が示す移行先 |
| --- | --- | --- | --- |
| `gpt-4o`（2024-11-20） | Legacy（新しく配置できる） | 2027-04-14 | `gpt-5.1` |
| `gpt-4.1-mini`（2025-04-14） | Deprecated（**このモデルを配置したことがないサブスクリプションでは、新しく配置できない**） | 2027-04-14 | `gpt-5-mini` |

（[廃止予定の一覧](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirement-schedule)と[段階の説明](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/model-retirements)、どちらも 2026-12-16 更新版。移行先は、リージョン単位のデプロイの欄）

!!! warning "2027-04-14 より後の見通しは、まだ立ちません"
    移行先の `gpt-5.1` と `gpt-5-mini` は、確認した時点で、Japan East の Standard の一覧に載っていません。リージョン単位の提供は最後になり、時期の保証もないとされています。
    Standard のデプロイは廃止のときに自動で後継へ更新されることがあり、一覧にまだ無いモデルでも、更新の処理で使えるようになる場合があるとされています。Japan East でそうなるかは分かりません。期限の後も使う予定なら、廃止予定の一覧を定期的に確かめ、次のどちらかも検討してください。

    - Regional Provisioned（`gpt-5.1`・`gpt-5-mini` などが Japan East の一覧にあります。最低購入量があり、単発の分析には割高になりがちです）
    - [ローカル LLM](local-llm-models.md) や [Amazon Bedrock の東京リージョン](amazon-bedrock.md)

埋め込み（意見の文章を数値に変える処理）のモデルは、`text-embedding-3-large`・`text-embedding-3-small`・`text-embedding-ada-002` が Japan East の Standard にあります。

## 広聴AIの設定

広聴AIのコードを変える必要はありません。**チャット用と埋め込み用の両方** のデプロイを Standard で作り、`.env` に書きます。

```dotenv
# チャット（意見の抽出・ラベル付け・要約）
AZURE_CHATCOMPLETION_ENDPOINT=https://your-resource.openai.azure.com
AZURE_CHATCOMPLETION_DEPLOYMENT_NAME=your-chat-deployment-name
AZURE_CHATCOMPLETION_VERSION=2024-10-21
AZURE_CHATCOMPLETION_API_KEY=your-key
# デプロイの中身のモデル名（下の説明を参照）
AZURE_CHATCOMPLETION_MODEL_NAME=gpt-4o

# 埋め込み
AZURE_EMBEDDING_ENDPOINT=https://your-resource.openai.azure.com
AZURE_EMBEDDING_DEPLOYMENT_NAME=your-embedding-deployment-name
AZURE_EMBEDDING_VERSION=2023-05-15
AZURE_EMBEDDING_API_KEY=your-key
```

- **片方だけでは足りません。** 埋め込みにも、抽出した意見の文章を送ります。埋め込みのデプロイが Global Standard なら、その文章は国外で処理されることがあります。
- **埋め込みを広聴AIのサーバの中で行う方法もあります。** 管理画面では「埋め込み処理をサーバ内で行う」を ON に、CLI では `"is_embedded_at_local": true` にします。この場合、`AZURE_EMBEDDING_*` は要りません。Azure の埋め込みとは分析結果が変わることがあります。
- **レポートを作るたびに、プロバイダが Azure になっているか確かめてください。** 管理画面の既定は OpenAI で、そのまま作ると OpenAI の API に送られます。`.env` に `NEXT_PUBLIC_USE_AZURE=true` を書いて管理画面をビルドし直すと、既定が Azure になります。CLI では設定ファイルに `"provider": "azure"` と書きます。省略すると OpenAI になります。
- **モデルが変わったら `AZURE_CHATCOMPLETION_MODEL_NAME` も直します。** 広聴AIは、このモデル名とデプロイ名から、推論モデル（GPT-5 系など）かどうかを判定して、送る値を変えます。`gpt-4o` から `gpt-5.1` に移ったのに古い名前のままだと、リクエストがエラーになることがあります（[詳しい説明](../development/model-catalog.md)）。
- **ポンチ絵の生成は Azure を使いません。** `OPENAI_API_KEY` と `REPORT_IMAGE_MODEL` を設定して生成すると、レポートの題名・概要・主な論点を OpenAI に送ります。国内で完結させるなら、設定しないでください。

書いた後は、`docker compose up -d --build` で作り直します。CLI での設定例は [CLI クイックスタート](../user-guide/cli-quickstart.md) にあります。

## この構成で満たせないこと

- **事業者も国内に限りたい場合**：Microsoft は米国の事業者なので、処理の場所を日本にしても、この条件は満たせません。
- **庁内のネットワークや端末から外に出したくない場合**：クラウドに送る構成なので、満たせません。

どちらの場合も、手元で動かす [ローカル LLM](local-llm-models.md) を検討してください。「国内」の意味と選択肢の整理は Issue [#1190](https://github.com/digitaldemocracy2030/kouchou-ai/issues/1190) にあります。

## LLM のほかに確かめる場所

LLM の処理を国内にしても、次のものは別に決める必要があります。

- 広聴AI本体（API・管理画面・公開ビューア）を動かす場所
- 入力データとレポートの保存先
- アプリのログの保存先
- バックアップの保存先

[Azure へのデプロイ](../deployment/azure.md)の手順は、広聴AI本体を Azure に置くためのものです。LLM は、その手順のままでは OpenAI の API を使います。Azure OpenAI を使うには、上の `AZURE_CHATCOMPLETION_*` などを、API のコンテナの環境変数に別に設定してください。
