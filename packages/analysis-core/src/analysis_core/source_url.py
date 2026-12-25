"""public_result.json の出典 URL の絞り込み。

report.html の出典リンクの絞り込み（steps/hierarchical_visualization.py の _safe_source_url）と同じ判定。
あちらは report.html の ZIP に同梱して単独で動かすファイルなので analysis_core を import できず、
こちらから import すると analysis_core.steps の hierarchical_visualization が工程の関数でなく module を
指すようになるので、steps パッケージの外に同じ判定を置く。2 つが同じに判定することはテストで見る。
"""

from typing import Any
from urllib.parse import urlparse


def safe_source_url(url: Any) -> str | None:
    """Return ``url`` only when it is an absolute http(s) URL, else ``None``."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    try:
        parsed = urlparse(url)
        # netloc だけでは "https://:80" や "https://user@" も通るので、ホスト名まで確かめる
        hostname = parsed.hostname
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not hostname:
        return None
    return url
