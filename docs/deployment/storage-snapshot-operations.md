# Storage Snapshot Operations

このページは、Azure Blob Storage を canonical store として使う現在の広聴AIで、
ローカルファイルシステムとの間でデータを行き来させる補助スクリプトの使い分けをまとめたものです。

## 何が canonical か

現在の通常運用では、レポートの canonical store は public `/reports` API ではなく
Azure Blob Storage です。生成後の成果物は `ReportSyncService` で storage に同期され、
API 起動時は `initialize_from_storage()` で status / reports / configs / inputs を復元します。

したがって、運用上の backup / restore は API scrape ではなく storage 直接操作を基準にします。

## 一覧を読めないとき、レポートの API は 503 を返す

`status/report_status.json` は、どのレポートがあるかと、公開・限定公開・非公開の別を持つ唯一のファイルです。
読めないまま空の一覧で動くと、公開中のレポートが「見つかりません」になり、次にレポートが完成したときに
storage の一覧を上書きして失います。そのため API は、起動はしますが、一覧を読めるまでレポートを扱う API に
503 を返します。

- 公開画面では、キャッシュ済みのレポートは表示され続けます。それ以外（一覧のページと、公開画面を再起動した直後のレポートを含む）はエラー画面になります
- 管理画面には、読めていない理由が出ます。レポートの作成・編集はできません
- API は約 30 秒おきに読み直します。原因が無くなれば、再起動しなくても元に戻ります

詳しい原因は、API のログの「レポート一覧を読めないため」の行に出ます。

| ログの内容 | 状態 | 対処 |
|---|---|---|
| `unreadable` | 通信・権限・設定のエラーで、読めないか、最初の一覧を作れない | 一時的な障害なら待つ。続くなら storage の設定と権限を確かめる |
| `broken` | JSON として壊れている（`Local report list` とあれば、API のローカルのファイル） | 控えなどから正しい一覧を置き直す |
| `missing` | レポートの出力（`outputs/`）はあるのに一覧が無い | 同上 |

- 控えが無いときは、`outputs/` と `configs/` から一覧を作り直します。公開範囲は一覧にしか無いので、いったんすべて非公開（`"visibility": "private"`）にして、確かめてから公開してください
- 一覧を失ったことを承知のうえで空から始めるときは、`{}` とだけ書いた `report_status.json` を storage の `status/` に置きます。それまでのレポートは画面に出なくなります
- 一覧も `outputs/` も無ければ新しい環境とみなし、API が空の一覧を storage に作ります
- レポートの結果・設定・入力を取得できないときは、一覧は壊れないので、警告を出して動き続けます

## スクリプト一覧

### 1. 接続確認

```bash
cd apps/api
rye run python scripts/test_storage.py
```

用途:
- storage client を初期化できるか確認する
- テストファイルを upload できるか確認する
- 同じ blob を download して内容一致するか確認する
- 保存済みの `status/report_status.json` を読み戻し、JSON として読めるか確認する（書き換えはしない。中身はログに出さない）

結果:
- すべて通れば終了コード 0、失敗すれば 1 を返す
- `report_status.json` もレポートの出力（`outputs/`）も無い場合は新しい環境とみなし、警告だけを出して成功とする
- レポートの出力があるのに `report_status.json` が無い場合は、一覧が失われているので失敗とする
- `STORAGE_TYPE=azure_blob` でない場合は、確認できていないので失敗とする

前提:
- `.env` または環境変数で `ADMIN_API_KEY`, `PUBLIC_API_KEY`, `OPENAI_API_KEY`, `STORAGE_TYPE`, `AZURE_BLOB_STORAGE_ACCOUNT_NAME`, `AZURE_BLOB_STORAGE_CONTAINER_NAME` を与える

これは手動で使う health check です。確かめるのは実行した人（または ID）の権限での読み書きで、API コンテナの権限ではありません。Azure へのデプロイの workflow では実行しません。レポート全件の退避や復元には使いません。

### 2. Storage からローカルへ復元

```bash
python tools/scripts/download_reports_from_azure.py
```

特定 slug だけ復元する場合:

```bash
python tools/scripts/download_reports_from_azure.py --slug your-report-slug
```

用途:
- Azure Blob Storage 上の canonical data をローカルファイルシステムへ落とす
- `status / reports / configs / inputs` を current layout に合わせて復元する
- deploy 前退避、ローカル調査、移行作業の基点に使う

前提:
- `.env` または環境変数で `ADMIN_API_KEY`, `PUBLIC_API_KEY`, `OPENAI_API_KEY`, `STORAGE_TYPE`, `AZURE_BLOB_STORAGE_ACCOUNT_NAME`, `AZURE_BLOB_STORAGE_CONTAINER_NAME` を与える

### 3. ローカルから Storage へアップロード

```bash
python tools/scripts/upload_reports_to_azure.py
```

用途:
- ローカルにあるレポートデータを Azure Blob Storage へアップロードする
- 既存のローカル成果物を storage-backed 運用へ移行する
- `status / outputs / configs / inputs` を storage layout に合わせてアップロードする

注意:
- この script は移行用途です。通常の分析実行後同期は `ReportSyncService` が担当します
- `.env` または環境変数で `STORAGE_TYPE`, `AZURE_BLOB_STORAGE_ACCOUNT_NAME`, `AZURE_BLOB_STORAGE_CONTAINER_NAME` を与える

## 使い分け

### 新規環境を立てた直後

1. `scripts/test_storage.py` で read/write と、既存データがあれば `report_status.json` の読み戻しを確認
2. 必要なら `download_reports_from_azure.py` で既存データを復元

### 既存 Azure 環境を壊す前に退避したい

1. `download_reports_from_azure.py` で storage snapshot をローカルへ落とす
2. その後に resource group cleanup や再構築を行う

### ローカルにしかない成果物を storage に寄せたい

1. `upload_reports_to_azure.py` を使う
2. 必要に応じて API 再起動または `initialize_from_storage()` で反映を確認する

## なぜ `fetch_reports.py` を使わないか

旧 `fetch_reports.py` は public `/reports` と `/reports/{slug}` を scrape する方式でした。
この方式では private / unlisted レポートを扱えず、canonical store も API 側に見えてしまいます。

現在は Blob Storage が本線なので、

- health check は `scripts/test_storage.py`
- restore は `download_reports_from_azure.py`
- migration upload は `upload_reports_to_azure.py`

に役割を分けています。
