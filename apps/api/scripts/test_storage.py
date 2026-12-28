#!/usr/bin/env python3
"""Azure Blob Storage接続テストと確認方法

このスクリプトはAzure Blob Storageへの接続をテストし、ファイルのアップロードと
ダウンロードが正常に動作するか確認します。続けて、保存済みのレポート一覧
（report_status.json）を読み戻し、JSON として読めることを確認します（書き換えはしません）。

すべて通れば終了コード 0、失敗すれば 1 を返します。デプロイの workflow はこの終了コードで
先へ進むかどうかを決めます。

実行方法:
    cd server && rye run python scripts/test_storage.py

出力例:
2025-09-25 12:31:44 [info     ] Logger setup complete          [app] json_logs=False log_file=stdout log_level=INFO
STORAGE_TYPE: azure_blob
AZURE_BLOB_STORAGE_ACCOUNT_NAME: <BLOB_STORAGE_NAME>
AZURE_BLOB_STORAGE_CONTAINER_NAME: kouchou-reports
Azure Blob Storage Account URL: https://<BLOB_STORAGE_NAME>.blob.core.windows.net
2025-09-25 12:31:44 [info     ] AzureBlobStorageServiceを使用します。アカウント: <BLOB_STORAGE_NAME> コンテナ: kouchou-reports [app]
Storage service initialized: AzureBlobStorageService
2025-09-25 12:31:46 [info     ] ファイルをアップロードしました。パス: 'test_upload.txt' パス: 'test/test_upload.txt' [app]
✅ Upload successful to: test/test_upload.txt
2025-09-25 12:31:47 [info     ] ファイルをダウンロードしました。パス: 'test/test_upload.txt' ローカルパス: 'test_download.txt' [app]
✅ Download and content verification successful: test/test_upload.txt
✅ report_status.json read-back successful

Azure Storage内のファイル確認方法:

1. Azure CLI を使用した確認:
   # 全ファイルのリスト表示
   az storage blob list --account-name <BLOB_STORAGE_NAME> --container-name kouchou-reports --output table

   # 特定レポートのファイル確認
   az storage blob list --account-name <BLOB_STORAGE_NAME> --container-name kouchou-reports \\
       --prefix "outputs/[REPORT-ID]" --output table

   # ファイルのダウンロード
   az storage blob download --account-name <BLOB_STORAGE_NAME> --container-name kouchou-reports \\
       --name "outputs/[REPORT-ID]/hierarchical_result.json" --file ./downloaded.json

2. Azure Storage Explorer での確認:
   - ストレージアカウント: <BLOB_STORAGE_NAME>
   - コンテナ: kouchou-reports
   - 表示設定: 「すべてのBlobと現在のバージョンがないBlob」を選択

   スクリーンショット: https://gyazo.com/81698c6fdf2532005c5b1cd5d9ac2298

   ファイル構造:
   kouchou-reports/
   ├── outputs/[REPORT-ID]/     # レポート出力ファイル
   │   ├── hierarchical_result.json
   │   ├── hierarchical_overview.txt
   │   └── その他の結果ファイル
   ├── configs/[REPORT-ID].json # パイプライン設定
   └── inputs/[REPORT-ID].csv   # 入力データ

3. Python での確認（このスクリプトの拡張例）:
   storage_service = get_storage_service()
   # AzureBlobStorageService の場合、container_client を使用してリスト取得可能

環境変数の確認:
   - STORAGE_TYPE=azure_blob
   - AZURE_BLOB_STORAGE_ACCOUNT_NAME=<BLOB_STORAGE_NAME>
   - AZURE_BLOB_STORAGE_CONTAINER_NAME=kouchou-reports

注意事項:
   - LocalStorageService（STORAGE_TYPE=local）では実際の外部ストレージ保存は行われないため、失敗として扱います
   - report_status.json もレポートの出力（outputs/）も無い場合は新しい環境とみなし、警告だけを出して成功とします
   - レポートの出力があるのに report_status.json が無い場合は、一覧が失われているので失敗として扱います
   - Azure Container Apps上で実行された場合、ローカル環境にはファイルが存在しません
"""

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path
from uuid import uuid4

# serverフォルダから実行する場合のパス設定
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import settings
from src.services.report_sync import ReportSyncService
from src.services.storage import AzureBlobStorageService, get_storage_service


def cleanup_remote_file(storage_service: AzureBlobStorageService, remote_path: str) -> None:
    """Remove the uploaded test blob."""
    try:
        storage_service.container_client.delete_blob(remote_path, delete_snapshots="include")
        print(f"🧹 Deleted remote test blob: {remote_path}")
    except Exception as e:
        print(f"⚠️ Failed to delete remote test blob: {remote_path} ({e})")


def check_read_write(storage_service: AzureBlobStorageService, work_dir: Path) -> bool:
    """Upload a test blob, download it again and compare the content."""
    remote_path = f"test/test_upload_{uuid4().hex}.txt"
    upload_path = work_dir / "test_upload.txt"
    download_path = work_dir / "test_download.txt"
    test_content = "Test upload to Azure Blob Storage"
    upload_path.write_text(test_content, encoding="utf-8")

    try:
        if not storage_service.upload_file(str(upload_path), remote_path):
            print("❌ Upload failed")
            return False
        print(f"✅ Upload successful to: {remote_path}")

        if not storage_service.download_file(remote_path, str(download_path)):
            print(f"❌ Download failed: {remote_path}")
            return False
        if download_path.read_text(encoding="utf-8") != test_content:
            print(f"❌ Downloaded content mismatch: {remote_path}")
            return False
        print(f"✅ Download and content verification successful: {remote_path}")
        return True
    finally:
        cleanup_remote_file(storage_service, remote_path)


def check_report_status(storage_service: AzureBlobStorageService, work_dir: Path) -> bool:
    """Read back the stored report_status.json without modifying it.

    非公開レポートの題名や slug を含むので、中身はログに出さない。
    """
    remote_path = f"{ReportSyncService.REMOTE_STATUS_FILE_PREFIX}/report_status.json"
    # download_file は「無い」と「読めない」をどちらも False で返すので、先に有無を確かめる
    container_client = storage_service.container_client
    if not container_client.get_blob_client(remote_path).exists():
        # レポートの出力が残っているなら、新しい環境ではなく一覧だけが失われている
        reports = container_client.list_blobs(name_starts_with=f"{ReportSyncService.REMOTE_REPORT_DIR_PREFIX}/")
        if next(iter(reports), None) is not None:
            print("❌ report_status.json is missing although report outputs exist")
            return False
        print("⚠️ report_status.json does not exist yet; skipping read-back (new environment)")
        return True

    local_path = work_dir / "report_status.json"
    if not storage_service.download_file(remote_path, str(local_path)):
        print("❌ report_status.json download failed")
        return False
    try:
        report_status = json.loads(local_path.read_text(encoding="utf-8"))
    except ValueError:
        print("❌ report_status.json is not valid JSON")
        return False
    if not isinstance(report_status, dict):
        print("❌ report_status.json is not a JSON object")
        return False
    print("✅ report_status.json read-back successful")
    return True


def main() -> int:
    print(f"STORAGE_TYPE: {settings.STORAGE_TYPE}")
    print(f"AZURE_BLOB_STORAGE_ACCOUNT_NAME: {settings.AZURE_BLOB_STORAGE_ACCOUNT_NAME}")
    print(f"AZURE_BLOB_STORAGE_CONTAINER_NAME: {settings.AZURE_BLOB_STORAGE_CONTAINER_NAME}")
    print(f"Azure Blob Storage Account URL: {settings.azure_blob_storage_account_url}")

    try:
        storage_service = get_storage_service()
        print(f"Storage service initialized: {storage_service.__class__.__name__}")
        if not isinstance(storage_service, AzureBlobStorageService):
            print("❌ Azure Blob Storage is not configured; set STORAGE_TYPE=azure_blob")
            return 1

        with tempfile.TemporaryDirectory() as work_dir:
            passed = check_read_write(storage_service, Path(work_dir)) and check_report_status(
                storage_service, Path(work_dir)
            )
        return 0 if passed else 1
    except Exception as e:
        print(f"❌ Error: {e}")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
