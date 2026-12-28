"""レポート一覧（report_status.json）を読めていない間、レポートを扱う API を 503 で断る。

読めていないのに空の一覧で動くと、公開中のレポートが 404 になり（公開画面はキャッシュした
ページも「見つかりません」に置き換える）、次にレポートが完成したときに、保存先に残っている
一覧を上書きして失う。「読めていない」を「0 件」と扱わず、読めるまで裏で読み直す。
"""

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from src.services.report_sync import StatusRestoreError
from src.utils.logger import setup_logger

logger = setup_logger()

RETRY_INTERVAL_SECONDS = 30
# 起動時に最初の読み込みを待つ上限。待つ間は死活確認に応答できず、Azure の手順の設定では
# 約 70 秒で再起動させられるので、それより短くする。超えたら 503 を返しながら読み込みを続ける
STARTUP_WAIT_SECONDS = 45

_RECOVERY_DOC = "対処は docs/deployment/storage-snapshot-operations.md にあります。"
# 管理画面にそのまま出す。認証の前にも返すので、保存先の名前やエラーの詳細は入れない（ログに出す）
MESSAGES = {
    "loading": "レポート一覧を読み込んでいます。しばらく待ってから、もう一度開いてください。",
    "unreadable": (
        "保存先からレポート一覧を読めていません。レポートが消えたとは限りません。自動で読み直しています。"
        f"続く場合は、保存先の設定と権限、API のログを確かめてください。{_RECOVERY_DOC}"
    ),
    "broken": (
        "レポート一覧のファイル（report_status.json）が壊れています。レポートの結果は、別のファイルに残っている"
        f"可能性があります。一覧を直すと自動で元に戻ります。{_RECOVERY_DOC}"
    ),
    "missing": (
        "レポートの結果はありますが、一覧のファイル（report_status.json）が見つかりません。"
        f"一覧を置き直すと自動で元に戻ります。{_RECOVERY_DOC}"
    ),
}

# 読めていない理由（MESSAGES のキー）。None なら読めている
_unavailable_reason: str | None = None


def require_report_list() -> None:
    """一覧を読めていなければ 503 を返す。レポートを扱う router の依存に付ける"""
    if _unavailable_reason is not None:
        raise HTTPException(
            status_code=503,
            detail=MESSAGES[_unavailable_reason],
            headers={"Retry-After": str(RETRY_INTERVAL_SECONDS), "Cache-Control": "no-store"},
        )


@contextmanager
def keep_loading_report_list(restore: Callable[[], None]) -> Iterator[None]:
    """restore が成功するまで裏で繰り返す。最初の 1 回は STARTUP_WAIT_SECONDS まで待つ"""
    global _unavailable_reason
    stopped = threading.Event()
    first_attempt_done = threading.Event()

    def run() -> None:
        global _unavailable_reason
        while not stopped.is_set():
            try:
                restore()
                reason = None
            except StatusRestoreError as e:
                reason = e.reason
                error = str(e)
            except Exception as e:
                # 保存先の設定の誤りなど。ここで抜けると、直っても 503 のままになる
                reason = "unreadable"
                error = f"{type(e).__name__}: {e}"
            if stopped.is_set():
                return
            if reason is None:
                logger.info("レポート一覧を読み込みました")
            elif reason != _unavailable_reason:  # 同じ理由の間は、繰り返しログに出さない
                logger.error(f"レポート一覧を読めないため、レポートの API は 503 を返します（{reason}）: {error}")
            _unavailable_reason = reason
            first_attempt_done.set()
            if reason is None:
                return
            stopped.wait(RETRY_INTERVAL_SECONDS)

    _unavailable_reason = "loading"
    thread = threading.Thread(target=run, name="report-list-loader", daemon=True)
    thread.start()
    first_attempt_done.wait(STARTUP_WAIT_SECONDS)
    try:
        yield
    finally:
        stopped.set()
        thread.join(timeout=1)
        _unavailable_reason = None
