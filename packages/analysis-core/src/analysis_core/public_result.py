"""公開用レポート結果 ``public_result.json`` を組み立てる。

``hierarchical_result.json`` は分析の全部入り（再分析用）で、設定を丸ごと抱えている。
公開 API・静的書き出し・ビューアが依存してよいのは、そこから **公開してよい項目だけを
ホワイトリストで写した** ``public_result.json`` の方とする。

ホワイトリストにした理由: 集計の ``_public_config`` は非公開キーを除くブラックリストで、
新しいステップや設定が増えると、明示的に除かない限りそのまま公開側へ出る。ユーザー API キーの
漏洩（GHSA-xr6j-6w48-xh62）はこの構造で起きた。公開用 artifact は逆向きに、ここに書いた
キーしか含めない。新しい項目を公開したいときは、このモジュールと
``docs/development/public-result.md`` の両方を更新する。

契約（キーの意味・互換性の扱い）は ``docs/development/public-result.md`` を参照。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from analysis_core.config import HIDE_COMMENTS_OPTION, OLD_HIDE_COMMENTS_OPTION
from analysis_core.core import utils as _utils
from analysis_core.opinion_sources import comment_source_fields, read_comment_ids
from analysis_core.source_url import safe_source_url

PUBLIC_RESULT_FILENAME = "public_result.json"
RESULT_FILENAME = "hierarchical_result.json"

# 互換性を壊す変更（キーの削除・意味の変更・型の変更）をしたときだけ上げる。
# 省略可能なキーを足すだけなら上げない（読み手は未知のキーを無視する）。
PUBLIC_RESULT_SCHEMA_VERSION = 2

ARGUMENT_KEYS = ("arg_id", "argument", "x", "y", "p", "cluster_ids", "attributes", "url")
CLUSTER_KEYS = ("level", "id", "label", "takeaway", "value", "parent", "density_rank_percentile")
PLAN_ITEM_KEYS = ("step", "run", "reason")
LAYOUT_KEYS = ("kind", "points", "meta")
OPPOSITION_AXIS_TEXT_KEYS = ("id", "cluster_id", "name", "left_pole", "right_pole")

# config のうち、公開ビューアが表示に使う項目だけ。
# 入れないもの: name / input / output_dir（内部の識別子）、status / previous / completed_jobs /
# lock_until / current_job*（実行状態。hierarchical_status.json の領分）、user_api_key などの秘密、
# ``_`` 始まりのランタイムキー、hide_original_comments_where の中身（何を隠したかは公開しない）、
# replacements（表示に使っていない）、timeout や local_llm_address などの実行環境。
CONFIG_SCALAR_KEYS = (
    "question",
    "intro",
    "model",
    "provider",
    "analysis_mode",
    "is_embedded_at_local",
    "enable_source_link",
    "enable_original_comments",
)
CONFIG_STEP_KEYS: dict[str, tuple[str, ...]] = {
    "extraction": (
        "workers",
        "limit",
        "properties",
        "categories",
        "category_batch_size",
        "source_code",
        "prompt",
        "model",
    ),
    "embedding": ("model", "source_code"),
    "hierarchical_clustering": ("cluster_nums", "source_code"),
    "hierarchical_initial_labelling": ("workers", "source_code", "prompt", "model"),
    "hierarchical_merge_labelling": ("workers", "source_code", "prompt", "model"),
    "hierarchical_overview": ("source_code", "prompt", "model"),
    "hierarchical_aggregation": ("source_code",),
    "hierarchical_visualization": ("source_code",),
    "opinion_classification": ("enabled", "labels"),
}

# 翻訳のうち表示に使わない生成メタ情報（モデル名など）は入れない
TRANSLATION_DROP_KEYS = ("meta",)

# 結果を書いたプログラムの名前・版と、書いた時刻（集計の generator_info が書く）
GENERATOR_KEYS = ("name", "version", "generated_at")


def _pick(obj: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    """dict から keys にあるものだけを（順序を保って）写す。dict でなければ空。"""
    if not isinstance(obj, dict):
        return {}
    return {key: obj[key] for key in keys if key in obj}


def _public_config_view(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}
    view: dict[str, Any] = _pick(config, CONFIG_SCALAR_KEYS)
    plan = config.get("plan")
    if isinstance(plan, list):
        view["plan"] = [_pick(item, PLAN_ITEM_KEYS) for item in plan if isinstance(item, dict)]
    for step, keys in CONFIG_STEP_KEYS.items():
        if isinstance(config.get(step), dict):
            view[step] = _pick(config[step], keys)
    return view


def _public_generator(generator: Any) -> dict[str, str]:
    if not isinstance(generator, dict):
        return {}
    return {key: generator[key] for key in GENERATOR_KEYS if isinstance(generator.get(key), str)}


def _public_comments(comments: Any, linked_ids: set[str]) -> dict[str, dict[str, str]]:
    if not isinstance(comments, dict):
        return {}
    public: dict[str, dict[str, str]] = {}
    for comment_id, value in comments.items():
        if str(comment_id) in linked_ids and isinstance(value, dict) and isinstance(value.get("comment"), str):
            public[str(comment_id)] = {"comment": value["comment"]}
    return public


def _public_translations(translations: Any) -> dict[str, Any]:
    if not isinstance(translations, dict):
        return {}
    public: dict[str, Any] = {}
    for language, entry in translations.items():
        if isinstance(entry, dict):
            public[language] = {k: v for k, v in entry.items() if k not in TRANSLATION_DROP_KEYS}
    return public


def _hidden_property_names(config: Any) -> set[str]:
    """``hierarchical_aggregation.hide_original_comments_where``（旧名 ``hidden_properties``）に指定した属性名。"""
    if not isinstance(config, dict):
        return set()
    aggregation = config.get("hierarchical_aggregation")
    if not isinstance(aggregation, dict):
        return set()
    # 改名前に作った結果ファイルには旧名で入っている。公開の直前なので、どちらに書かれていても外す
    conditions = [aggregation.get(option) for option in (HIDE_COMMENTS_OPTION, OLD_HIDE_COMMENTS_OPTION)]
    return {str(name) for hidden in conditions if isinstance(hidden, dict) for name in hidden}


def _public_property_map(property_map: Any, config: Any) -> dict[str, dict[str, Any]]:
    """属性表を写す。``hide_original_comments_where`` に指定した属性は列ごと外す。

    この設定が隠すのは元コメントの本文で、そのコメントから抽出した意見は残る（#1180）。今の集計は指定した
    属性を属性表に書かないが、以前の結果ファイルには値が意見ごとに入っているので、ここでも外す。
    """
    if not isinstance(property_map, dict):
        return {}
    hidden = _hidden_property_names(config)
    return {
        str(prop): dict(values)
        for prop, values in property_map.items()
        if isinstance(values, dict) and str(prop) not in hidden
    }


def _public_layouts(layouts: Any) -> dict[str, Any]:
    if not isinstance(layouts, dict):
        return {}
    return {layout_id: _pick(layout, LAYOUT_KEYS) for layout_id, layout in layouts.items() if isinstance(layout, dict)}


def _public_opposition_axes(
    axes: Any, clusters: list[dict[str, Any]], arguments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """公開用に添付した軸から、存在するクラスタ・意見に対応する表示項目だけを写す。"""
    if not isinstance(axes, list) or not axes:
        return []
    cluster_ids = {
        c["id"] for c in clusters if isinstance(c.get("id"), str) and isinstance(c.get("level"), int) and c["level"] > 0
    }
    memberships = {
        arg["arg_id"]: {key for key in arg["cluster_ids"] if isinstance(key, str)}
        for arg in arguments
        if isinstance(arg.get("arg_id"), str) and isinstance(arg.get("cluster_ids"), list)
    }
    public = []
    used_ids = set()
    for axis in axes:
        text = _pick(axis, OPPOSITION_AXIS_TEXT_KEYS)
        if any(not isinstance(text.get(key), str) or not text[key].strip() for key in OPPOSITION_AXIS_TEXT_KEYS):
            continue
        cluster_id = text["cluster_id"]
        if text["id"] in used_ids or cluster_id not in cluster_ids or not isinstance(axis.get("scores"), dict):
            continue
        used_ids.add(text["id"])
        scores = {
            arg_id: score
            for arg_id, score in axis["scores"].items()
            if cluster_id in memberships.get(arg_id, ())
            and (score is None or (isinstance(score, int) and not isinstance(score, bool) and 1 <= score <= 6))
        }
        public_axis = {**text, "scores": scores}
        for key in ("agreements", "conflicts"):
            if isinstance(points := axis.get(key), list):
                public_axis[key] = [point for point in points if isinstance(point, str) and point.strip()]
        public.append(public_axis)
    return public


def build_public_result(result: dict[str, Any]) -> dict[str, Any]:
    """``hierarchical_result.json`` の内容から、公開用 artifact の dict を作る。

    入力は変更しない。ここに列挙していないキーは、どの深さにあっても出力に含めない。
    """
    arguments = []
    linked_ids: set[str] = set()
    for arg in result.get("arguments") or []:
        if isinstance(arg, dict):
            ids = read_comment_ids(arg)
            public_arg = _pick(arg, ARGUMENT_KEYS)
            if "url" in public_arg:
                # 公開する出典 URL は、report.html の出典リンクと同じく、ホスト名のある http(s) だけにする
                public_arg["url"] = safe_source_url(public_arg["url"])
            arguments.append({**public_arg, **comment_source_fields(ids)})
            linked_ids.update(ids)
    config = _public_config_view(result.get("config"))
    allow_bodies = config.get("enable_original_comments") is True
    public: dict[str, Any] = {
        "schema_version": PUBLIC_RESULT_SCHEMA_VERSION,
        "arguments": arguments,
        "clusters": [
            _pick(cluster, CLUSTER_KEYS) for cluster in result.get("clusters") or [] if isinstance(cluster, dict)
        ],
        "comments": _public_comments(result.get("comments"), linked_ids) if allow_bodies else {},
        "propertyMap": _public_property_map(result.get("propertyMap"), result.get("config")),
        "translations": _public_translations(result.get("translations")),
        "overview": str(result.get("overview") or ""),
        "config": config,
    }
    if isinstance(result.get("comment_num"), int):
        public["comment_num"] = result["comment_num"]
    generator = _public_generator(result.get("generator"))
    if generator:
        public["generator"] = generator
    opposition_axes = _public_opposition_axes(result.get("opposition_axes"), public["clusters"], public["arguments"])
    if opposition_axes:
        public["opposition_axes"] = opposition_axes
    layouts = _public_layouts(result.get("layouts"))
    if layouts:
        public["layouts"] = layouts
        default_layout_id = result.get("default_layout_id")
        if isinstance(default_layout_id, str) and default_layout_id:
            public["default_layout_id"] = default_layout_id
    return public


def public_result_path(result_path: str | Path) -> Path:
    """``hierarchical_result.json`` のパスから、隣に置く ``public_result.json`` のパスを返す。"""
    return Path(result_path).with_name(PUBLIC_RESULT_FILENAME)


def write_result_files(result_path: str | Path, result: dict[str, Any]) -> Path:
    """``hierarchical_result.json`` と、そこから作った ``public_result.json`` を書く。

    結果ファイルを書く（作り直す）場所はすべてここを通す。片方だけ更新すると公開用 artifact が
    古いままになるため、集計・レイアウト生成・翻訳のどれが結果を書いても両方をそろえる。
    どちらも一時ファイルに書いてから差し替える。戻り値は公開用 artifact のパス。
    """
    result_path = Path(result_path)
    _utils.write_json_atomic(result_path, result)
    public_path = public_result_path(result_path)
    _utils.write_json_atomic(public_path, build_public_result(result))
    return public_path
