"""
Pipeline configuration management.

This module handles loading, validation, and management of pipeline configurations.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# OpenAI の既定のチャットモデル。model を省略した時に使う（gpt-4o 系・gpt-4.1 系は 2027-01-14 に提供終了）
DEFAULT_CHAT_MODEL = "gpt-5.6-luna"


@dataclass
class StepConfig:
    """Configuration for a single pipeline step."""

    name: str
    enabled: bool = True
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineConfig:
    """Main pipeline configuration."""

    # Input/Output
    input_path: Path
    output_dir: Path

    # Analysis settings
    question: str
    intro: str = ""
    model: str = DEFAULT_CHAT_MODEL
    provider: str = "openai"

    # Step configurations
    steps: dict[str, StepConfig] = field(default_factory=dict)

    # Runtime state
    status: str = "pending"

    @classmethod
    def from_json(cls, path: Path) -> "PipelineConfig":
        """Load configuration from a JSON file."""
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return cls(
            input_path=Path(data.get("input", "")),
            output_dir=Path(data.get("output_dir", "")),
            question=data.get("question", ""),
            intro=data.get("intro", ""),
            model=data.get("model", DEFAULT_CHAT_MODEL),
            provider=data.get("provider", "openai"),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to a dictionary."""
        return {
            "input": str(self.input_path),
            "output_dir": str(self.output_dir),
            "question": self.question,
            "intro": self.intro,
            "model": self.model,
            "provider": self.provider,
            "status": self.status,
        }


def load_config(path: Path) -> dict[str, Any]:
    """
    Load a legacy configuration file.

    This function maintains compatibility with the pre-workflow JSON
    configuration format still embedded in older reports.
    """
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(config: dict[str, Any], path: Path) -> None:
    """Save configuration to a JSON file."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def validate_clustering_seed(value: Any, step: str) -> int | None:
    """Validate the optional seed shared by UMAP and KMeans."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**32:
        raise ValueError(f"{step}.random_seed must be an integer between 0 and {2**32 - 1} or null, got {value!r}")
    return value


def validate_sample_seed(extraction: dict[str, Any]) -> None:
    """extraction.sample_seed を検査する。種がある時は、選ぶ件数になる limit も見る。"""
    seed = extraction.get("sample_seed")
    if seed is None:
        return
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError(f"extraction.sample_seed must be an integer between 0 and {2**32 - 1} or null, got {seed!r}")
    limit = extraction.get("limit", 1)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"extraction.limit must be a positive integer when sample_seed is set, got {limit!r}")


# 元コメントの本文を公開しない条件（列名 → 隠す値のリスト）。hierarchical_aggregation のオプション。
HIDE_COMMENTS_OPTION = "hide_original_comments_where"
# 旧名。属性や意見まで隠すように読めるので改名した（#1180）。既存の設定・実行記録・結果ファイルに残っている。
OLD_HIDE_COMMENTS_OPTION = "hidden_properties"


def same_hide_comments_condition(a: Any, b: Any) -> bool:
    """隠す条件が同じか。Python では True == 1 だが、隠す値としては別物なので、JSON の表記で比べる。"""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def rename_old_aggregation_options(aggregation: Any) -> Any:
    """hierarchical_aggregation の設定にある旧名を、新しい名前に直した写しを返す（旧名が無ければそのまま）。

    新旧に違う条件が書かれていたら、どちらを隠すつもりか分からないのでエラーにする。
    """
    if not isinstance(aggregation, dict) or OLD_HIDE_COMMENTS_OPTION not in aggregation:
        return aggregation
    renamed = dict(aggregation)
    old = renamed.pop(OLD_HIDE_COMMENTS_OPTION)
    new = renamed.get(HIDE_COMMENTS_OPTION)
    if old and new and not same_hide_comments_condition(old, new):
        raise ValueError(
            f"hierarchical_aggregation に {HIDE_COMMENTS_OPTION} と旧名の {OLD_HIDE_COMMENTS_OPTION} が"
            f"違う内容で書かれています。{HIDE_COMMENTS_OPTION} だけにまとめてください。"
        )
    renamed[HIDE_COMMENTS_OPTION] = new or old or {}
    return renamed
