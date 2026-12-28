import json
import os
from pathlib import Path
from typing import Literal

from src.config import settings
from src.schemas.report import ReportStatus
from src.services.storage import get_storage_service
from src.utils.logger import setup_logger

logger = setup_logger()


class StatusRestoreError(Exception):
    """レポート一覧（report_status.json）を起動時に読めなかったことを表す例外"""

    def __init__(self, reason: Literal["unreadable", "broken", "missing"], message: str):
        super().__init__(message)
        self.reason = reason


def _read_status_file(path: Path) -> dict:
    """一覧を読む。壊れていれば StatusRestoreError（非公開レポートの題名を含むので、中身は出さない）"""
    try:
        report_status = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise StatusRestoreError("broken", f"{path.name} is not valid JSON") from None
    if not isinstance(report_status, dict):
        raise StatusRestoreError("broken", f"{path.name} is not a JSON object")
    return report_status


class ReportSyncService:
    REMOTE_INPUT_DIR_PREFIX = "inputs"
    REMOTE_REPORT_DIR_PREFIX = "outputs"
    REMOTE_STATUS_FILE_PREFIX = "status"
    REMOTE_CONFIG_DIR_PREFIX = "configs"
    LOCAL_STATUS_FILE_PATH = settings.DATA_DIR / "report_status.json"
    PRESERVED_REPORT_FILES = (
        ".json",
        "final_result_with_comments.csv",
        "embeddings.pkl",
        "hierarchical_initial_labels.csv",
        "hierarchical_merge_labels.csv",
        "hierarchical_result.json",
        "public_result.json",
        "args.csv",
        "hierarchical_clusters.csv",
        "relations.csv",
        "hierarchical_overview.txt",
    )
    # 起動時（initialize_from_storage）に全レポート分を取得するファイル。
    # CSV ダウンロード（final_result_with_comments.csv）、クラスタラベルの編集（hierarchical_merge_labels.csv）、
    # 編集後の再集計（args.csv / relations.csv / hierarchical_clusters.csv / hierarchical_overview.txt）は
    # ローカルのファイルを前提にし、その場では取得しないので、ここに含める。
    # embeddings.pkl と hierarchical_initial_labels.csv は複製（再利用）でしか使わず、複製時に
    # report_duplicate._ensure_source_artifacts が足りない分を取得するので、起動時には取らない。
    # 生成後のローカル掃除（_cleanup_report_files）は従来どおり PRESERVED_REPORT_FILES を残す。
    STARTUP_REPORT_FILES = tuple(
        name for name in PRESERVED_REPORT_FILES if name not in ("embeddings.pkl", "hierarchical_initial_labels.csv")
    )
    # ``report.html`` is intentionally excluded. The Web product uses
    # ``hierarchical_result.json`` as the canonical stored/distributed artifact
    # and renders it in public-viewer; the self-contained HTML report is for
    # CLI-side local inspection only.
    # ``public_result.json`` is the whitelisted public view of the result
    # (docs/development/public-result.md) and is kept next to it.

    def __init__(self):
        self.storage_service = get_storage_service()

    def sync_status_file_to_storage(self) -> bool:
        """ステータスファイルをストレージにアップロードする

        Returns:
            bool: アップロードに成功した場合はTrue
        """
        if not self.LOCAL_STATUS_FILE_PATH.exists():
            logger.warning(f"Status file does not exist: {self.LOCAL_STATUS_FILE_PATH}")
            return False

        remote_status_file_path = f"{self.REMOTE_STATUS_FILE_PREFIX}/report_status.json"
        return bool(self.storage_service.upload_file(str(self.LOCAL_STATUS_FILE_PATH), remote_status_file_path))

    def sync_report_file_to_storage(self, slug: str, filename: str) -> bool:
        """レポートディレクトリ内の単一ファイル（例: visualization_config.json）をストレージにアップロードする

        Returns:
            bool: アップロードに成功した場合はTrue
        """
        local_file_path = settings.REPORT_DIR / slug / filename
        if not local_file_path.exists():
            logger.warning(f"レポートファイルが存在しません: {local_file_path}")
            return False

        remote_file_path = f"{self.REMOTE_REPORT_DIR_PREFIX}/{slug}/{filename}"
        return bool(self.storage_service.upload_file(str(local_file_path), remote_file_path))

    def _cleanup_report_files(self, report_dir: Path) -> bool:
        """レポートディレクトリから保持すべきファイル以外を削除する

        Args:
            report_dir: 削除対象のレポートディレクトリパス

        Returns:
            bool: 削除に成功した場合はTrue、失敗した場合はFalse
        """
        try:
            for root, _, files in os.walk(report_dir):
                for file in files:
                    # 保持すべきファイルは残し、それ以外は削除
                    if not file.endswith(self.PRESERVED_REPORT_FILES):
                        file_path = os.path.join(root, file)
                        os.remove(file_path)
                        logger.info(f"ファイルを削除しました: {file_path}")

            logger.info(f"レポートディレクトリから保持すべきファイル以外を削除しました: {report_dir}")
            return True
        except Exception as e:
            logger.error(f"レポートディレクトリのクリーンアップに失敗しました: {report_dir} エラー: {str(e)}")
            return False

    def _cleanup_file(self, file_path: Path) -> bool:
        """ファイルを削除する

        Args:
            file_path: 削除対象のファイルパス

        Returns:
            bool: 削除に成功した場合はTrue、失敗した場合はFalse
        """
        try:
            file_path.unlink()
            logger.info(f"ローカルファイルを削除しました: {file_path}")
            return True
        except Exception as e:
            logger.error(f"ローカルファイルの削除に失敗しました: {file_path} エラー: {str(e)}")
            return False

    def sync_report_files_to_storage(self, slug: str) -> bool:
        """レポートの中間ファイルと結果ファイルをストレージにアップロードし、保持すべきファイル以外を削除する

        Returns:
            bool: アップロードに成功した場合はTrue、失敗した場合（ディレクトリが無い場合を含む）はFalse
        """

        report_dir = settings.REPORT_DIR / slug
        if not report_dir.exists():
            logger.warning(f"レポートディレクトリが存在しません: {report_dir}")
            return False

        local_dir = settings.REPORT_DIR / slug
        remote_dir_prefix = f"{self.REMOTE_REPORT_DIR_PREFIX}/{slug}"

        # ファイルをストレージにアップロード
        upload_success = self.storage_service.upload_directory(str(local_dir), remote_dir_prefix)

        # アップロードが成功した場合、保持すべきファイル以外を削除
        if upload_success:
            self._cleanup_report_files(local_dir)
        return bool(upload_success)

    def sync_input_file_to_storage(self, slug: str) -> bool:
        """入力ファイルをストレージにアップロードし、アップロード後にローカルファイルを削除する

        Returns:
            bool: アップロードに失敗した場合はFalse（ローカルにファイルが無くアップロード対象が無い場合はTrue）
        """
        input_file_path = settings.INPUT_DIR / f"{slug}.csv"
        if not input_file_path.exists():
            logger.warning(f"入力ファイルが存在しません: {input_file_path}")
            return True

        remote_input_file_path = f"{self.REMOTE_INPUT_DIR_PREFIX}/{slug}.csv"

        # ファイルをストレージにアップロード
        return bool(self.storage_service.upload_file(str(input_file_path), remote_input_file_path))

    def sync_config_file_to_storage(self, slug: str) -> bool:
        """設定ファイルをストレージにアップロードする

        Returns:
            bool: アップロードに失敗した場合はFalse（ローカルにファイルが無くアップロード対象が無い場合はTrue）
        """
        config_file_path = settings.CONFIG_DIR / f"{slug}.json"
        if not config_file_path.exists():
            logger.warning(f"設定ファイルが存在しません: {config_file_path}")
            return True

        remote_config_file_path = f"{self.REMOTE_CONFIG_DIR_PREFIX}/{slug}.json"
        return bool(self.storage_service.upload_file(str(config_file_path), remote_config_file_path))

    def download_status_file_from_storage(self) -> bool:
        """ステータスファイルをストレージからダウンロードする

        Returns:
            bool: ダウンロードに成功した場合はTrue、失敗した場合はFalse
        """
        # 予期せぬ上書きを避けるため、statusファイルが存在し中身が空でない場合はダウンロードをスキップする
        if self.LOCAL_STATUS_FILE_PATH.exists() and self.LOCAL_STATUS_FILE_PATH.stat().st_size > 0:
            with open(self.LOCAL_STATUS_FILE_PATH, encoding="utf-8") as f:
                report_status = json.load(f)
            if report_status:  # データが存在する場合はスキップ
                logger.info(
                    "ステータスファイルが存在していますが、中身が空ではありません。ダウンロードをスキップします"
                )
                return True

        try:
            remote_status_file_path = f"{self.REMOTE_STATUS_FILE_PREFIX}/report_status.json"
            return self.storage_service.download_file(remote_status_file_path, str(self.LOCAL_STATUS_FILE_PATH))
        except FileNotFoundError:
            logger.warning(f"ストレージにステータスファイルが存在しません: {remote_status_file_path}")
            return False
        except Exception as e:
            logger.error(f"ステータスファイルのダウンロードに失敗しました: {e}")
            return False

    def restore_status_file(self) -> None:
        """起動時に、ストレージからレポート一覧を復元する。読めなければ、空の一覧とみなさずに例外を投げる

        レポートがまだ無い環境では、空の一覧をストレージに作る。以後は「一覧が無い」を、失われた
        ものとして扱える。書き込めないことにも、分析に費用をかける前に気づける。

        Raises:
            StatusRestoreError: 一覧を読めない、壊れている、またはレポートの出力があるのに一覧が無い場合
        """
        local_path = self.LOCAL_STATUS_FILE_PATH
        if local_path.exists() and local_path.stat().st_size > 0:
            try:
                report_status = _read_status_file(local_path)
            except StatusRestoreError as e:
                raise StatusRestoreError("broken", f"Local report list is broken: {local_path} ({e})") from None
            if report_status:
                logger.info("ローカルにレポート一覧があるため、ダウンロードをスキップします")
                return

        remote_path = f"{self.REMOTE_STATUS_FILE_PREFIX}/report_status.json"
        try:
            found = self.storage_service.fetch_file(remote_path, str(local_path))
            lost = not found and self.storage_service.has_files(f"{self.REMOTE_REPORT_DIR_PREFIX}/")
            if not found and not lost:
                self.storage_service.create_file(remote_path, b"{}")
        except Exception as e:
            raise StatusRestoreError("unreadable", f"Failed to read or create {remote_path} in storage: {e}") from e
        if lost:
            raise StatusRestoreError("missing", f"{remote_path} is missing in storage although report outputs exist")
        if not found:
            logger.info("保存済みのレポートが無いため、空の一覧で始めます")
            return

        try:
            _read_status_file(local_path)
        except StatusRestoreError as e:
            # 残すと、ストレージ側を直しても、壊れたローカルの一覧を読んでしまう
            local_path.unlink()
            raise StatusRestoreError("broken", f"{remote_path} in storage is broken ({e})") from None

    def _download_directory_from_storage(
        self,
        remote_dir_prefix: str,
        local_dir: Path,
        target_suffixes: tuple[str, ...],
        file_type_name: str,
        exclude_subdirs: tuple[str, ...] | None = None,
    ) -> bool:
        """ストレージからディレクトリをダウンロードする汎用関数

        Args:
            remote_dir_prefix: リモートディレクトリのプレフィックス
            local_dir: ローカルディレクトリのパス
            target_suffixes: ダウンロード対象のファイル拡張子のタプル
            file_type_name: ログメッセージで使用するファイルタイプ名
            exclude_subdirs: プレフィックス直下で取得しないディレクトリ名（None なら指定しない）

        Returns:
            bool: ダウンロードに成功した場合はTrue、失敗した場合はFalse
        """
        kwargs = {} if exclude_subdirs is None else {"exclude_subdirs": exclude_subdirs}
        try:
            return self.storage_service.download_directory(
                remote_dir_prefix,
                str(local_dir),
                target_suffixes=target_suffixes,
                **kwargs,
            )
        except FileNotFoundError:
            logger.warning(f"ストレージに{file_type_name}が存在しません: {remote_dir_prefix}")
            return False
        except Exception as e:
            logger.error(f"{file_type_name}のダウンロードに失敗しました: {e}")
            return False

    def _deleted_report_slugs(self) -> tuple[str, ...]:
        """ローカルのステータスファイルから、論理削除（status=deleted）済みのレポートの slug を返す

        ステータスファイルが無い・読めない場合は空タプルを返す（何も除外しない）。
        """
        try:
            with open(self.LOCAL_STATUS_FILE_PATH, encoding="utf-8") as f:
                report_status = json.load(f)
        except FileNotFoundError:
            return ()
        except Exception as e:
            logger.warning(f"ステータスファイルを読めないため、削除済みレポートも取得します: {e}")
            return ()
        if not isinstance(report_status, dict):
            return ()
        return tuple(
            slug
            for slug, entry in report_status.items()
            if isinstance(entry, dict) and entry.get("status") == ReportStatus.DELETED.value
        )

    def download_all_report_results_from_storage(self) -> bool:
        """起動時に、全レポートの成果物のうち STARTUP_REPORT_FILES に当たるものをストレージからダウンロードする

        論理削除（status=deleted）済みのレポートは取得しない。ステータスファイルは先に
        download_status_file_from_storage で用意しておく。

        Returns:
            bool: ダウンロードに成功した場合はTrue、失敗した場合はFalse
        """
        return self._download_directory_from_storage(
            self.REMOTE_REPORT_DIR_PREFIX,
            settings.REPORT_DIR,
            self.STARTUP_REPORT_FILES,
            "レポートファイル",
            exclude_subdirs=self._deleted_report_slugs(),
        )

    def download_all_config_files_from_storage(self) -> bool:
        """設定ファイルをストレージからダウンロードする

        Returns:
            bool: ダウンロードに成功した場合はTrue、失敗した場合はFalse
        """
        return self._download_directory_from_storage(
            self.REMOTE_CONFIG_DIR_PREFIX, settings.CONFIG_DIR, (".json",), "設定ファイル"
        )

    def download_all_input_files_from_storage(self) -> bool:
        """入力ファイルをストレージからダウンロードする

        Returns:
            bool: ダウンロードに成功した場合はTrue、失敗した場合はFalse
        """
        return self._download_directory_from_storage(
            self.REMOTE_INPUT_DIR_PREFIX, settings.INPUT_DIR, (".csv",), "入力ファイル"
        )

    def download_input_file(self, slug: str) -> bool:
        """指定した入力ファイルをストレージからダウンロードする"""
        remote_input_file_path = f"{self.REMOTE_INPUT_DIR_PREFIX}/{slug}.csv"
        local_input_file_path = settings.INPUT_DIR / f"{slug}.csv"
        try:
            local_input_file_path.parent.mkdir(parents=True, exist_ok=True)
            self.storage_service.download_file(remote_input_file_path, str(local_input_file_path))
            return local_input_file_path.exists()
        except Exception as e:
            logger.error(f"入力ファイルのダウンロードに失敗しました: {e}")
            return False

    def download_report_artifacts(self, slug: str, patterns: list[str] | tuple[str, ...]) -> bool:
        """指定した成果物のみストレージからダウンロードする"""
        (settings.REPORT_DIR / slug).mkdir(parents=True, exist_ok=True)
        return self._download_directory_from_storage(
            f"{self.REMOTE_REPORT_DIR_PREFIX}/{slug}",
            settings.REPORT_DIR / slug,
            tuple(patterns),
            "レポートファイル",
        )


def initialize_from_storage() -> bool:
    """サーバー起動時にストレージからファイルを初期化する

    Returns:
        bool: 初期化に成功した場合はTrue、一覧以外の取得に失敗した場合はFalse

    Raises:
        StatusRestoreError: レポート一覧を読めなかった場合
    """
    report_sync_service = ReportSyncService()
    report_sync_service.restore_status_file()
    try:
        reports_success = report_sync_service.download_all_report_results_from_storage()
    except Exception as e:
        logger.error(f"レポートファイルのダウンロードに失敗しました: {e}")
        return False

    try:
        config_success = report_sync_service.download_all_config_files_from_storage()
    except Exception as e:
        logger.error(f"設定ファイルのダウンロードに失敗しました: {e}")
        return False
    try:
        input_success = report_sync_service.download_all_input_files_from_storage()
    except Exception as e:
        logger.error(f"入力ファイルのダウンロードに失敗しました: {e}")
        return False

    return reports_success and config_success and input_success
