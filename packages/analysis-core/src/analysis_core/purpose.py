"""分析の用途（設定の purpose）。用途は、設定に書かれていない項目の既定値だけを変える。"""

from typing import Any

GENERAL = "general"
PUBLIC_COMMENT = "public_comment"
PURPOSES = (GENERAL, PUBLIC_COMMENT)


def apply_purpose_defaults(config: dict[str, Any]) -> None:
    """purpose を検査し、未指定の項目に用途ごとの既定値を入れる。書かれている値は変えない。

    ほかの既定値を補う前に呼ぶ（後だと、どれが利用者の書いた値か分からなくなる）。
    """
    purpose = config.get("purpose", GENERAL)
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown purpose: {purpose!r}. Valid values: {', '.join(PURPOSES)}")
    if purpose != PUBLIC_COMMENT:
        return

    # prompts は steps を読み込み、steps は core を読み込むので、先頭で import すると循環する
    from analysis_core.prompts import PUBLIC_COMMENT_EXTRACTION_PROMPT

    config.setdefault("is_pubcom", True)
    extraction = config.get("extraction") or {}
    if "prompt" in extraction:
        if extraction["prompt"] != PUBLIC_COMMENT_EXTRACTION_PROMPT:
            print("Note: 'extraction.prompt' is set, so the public_comment extraction prompt is not used.")
        return
    # 呼び出し元の dict を書き換えないよう、新しい dict にする
    config["extraction"] = {**extraction, "prompt": PUBLIC_COMMENT_EXTRACTION_PROMPT}
