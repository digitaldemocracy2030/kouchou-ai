"""Azure OpenAI の設定を疑う失敗に添える、確認先の案内。

API バージョンの欄にモデルのバージョンを書く、別のリソースの値を混ぜる、といった設定違いは、
SDK の例外だけでは原因にたどり着きにくい。原因は断定せず、確かめる環境変数を示す。
"""

import logging
import threading

import openai

CHAT_ENV_PREFIX = "AZURE_CHATCOMPLETION"
EMBEDDING_ENV_PREFIX = "AZURE_EMBEDDING"

# 設定違いで起きうる失敗の型名。ExtractionBatchError は失敗を型名で持つので、型名で比べる
CONFIG_FAILURE_NAMES = frozenset({"NotFoundError", "APIConnectionError", "BadRequestError"})

_logged_prefixes: set[str] = set()
_logged_lock = threading.Lock()


def azure_config_hint(env_prefix: str) -> str:
    # DEPLOYMENT_NAME などに接頭辞を付けると 32 文字以上になり、status に書くときに
    # redact_secrets がキーとみなして伏せるので、接頭辞は VERSION だけに付ける
    return (
        f"Azure の設定も確認してください。{env_prefix}_VERSION にはモデルのバージョンではなく API バージョンを"
        "設定してください。ENDPOINT・DEPLOYMENT_NAME・API_KEY も同じ Azure リソースの設定か確認してください。"
    )


def log_azure_config_hint(error: openai.OpenAIError, env_prefix: str) -> None:
    """設定違いで起きうる失敗なら、案内をログに出す。

    並列の要求が同じ理由で一斉に失敗するので、案内はプロセス（1 回の分析）で 1 度だけにする。
    """
    # APITimeoutError は APIConnectionError の子クラスだが、型名で比べるので含まれない
    if type(error).__name__ not in CONFIG_FAILURE_NAMES or getattr(error, "code", None) == "content_filter":
        return
    with _logged_lock:
        if env_prefix in _logged_prefixes:
            return
        _logged_prefixes.add(env_prefix)
    logging.error(azure_config_hint(env_prefix))
