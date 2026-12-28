import re

from fastapi import HTTPException

# Slug validation pattern: alphanumeric, underscore, hyphen only
SLUG_PATTERN = re.compile(r"[A-Za-z0-9_-]+")

# 公開ビューアのページや、静的サイトの書き出し（shell_export.py）の出力と重なる名前。
# レポートの ID に使うと、ページが表示されなかったり、全件の書き出しが失敗したりする。
RESERVED_SLUGS = frozenset({"404", "__shell__", "_next", "_not-found", "data", "dev", "faq", "images", "js", "meta"})


def validate_slug(slug: str) -> None:
    """Validate slug to prevent path traversal attacks.

    Args:
        slug: The slug to validate

    Raises:
        HTTPException: If slug contains invalid characters or path traversal attempts
    """
    if not slug or not SLUG_PATTERN.fullmatch(slug):
        raise HTTPException(status_code=400, detail="Invalid slug format")


def reject_reserved_slug(slug: str) -> None:
    """新しく作るレポートの ID が予約名なら 400 にする。

    予約名のレポートが既にあっても操作できるよう、validate_slug とは分け、作成と複製のときだけ使う。
    """
    if slug.casefold() in RESERVED_SLUGS:
        raise HTTPException(status_code=400, detail=f"ID「{slug}」は使えません。別のIDを指定してください")
