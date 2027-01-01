"""Generate a convenient JSON output file."""

import json
import logging
import os
from collections import defaultdict
from collections.abc import Collection
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TypedDict

import numpy as np
import polars as pl

from analysis_core.config import HIDE_COMMENTS_OPTION, rename_old_aggregation_options
from analysis_core.core.utils import atomic_output_path, read_input_csv
from analysis_core.opinion_sources import CommentReferences, comment_source_fields
from analysis_core.public_result import write_result_files
from analysis_core.steps.extraction import extraction_diagnostics_path, filter_empty_comments, select_comments
from analysis_core.steps.hierarchical_translation import TRANSLATIONS_FILENAME, fresh_translations
from analysis_core.steps.opinion_attributes import (
    OPINION_SCORE_ATTRIBUTES,
    configured_opinion_attributes,
    validate_input_attribute_collisions,
)


def json_serialize_numpy(obj: Any) -> Any:
    """
    Recursively convert NumPy data types to native Python types for JSON serialization.

    Args:
        obj: Any Python object which might contain NumPy data types

    Returns:
        The same object structure with NumPy types converted to Python native types
    """
    if isinstance(obj, np.integer):
        return int(obj)
    elif isinstance(obj, np.floating):
        return float(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, dict):
        return {k: json_serialize_numpy(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [json_serialize_numpy(item) for item in obj]
    elif isinstance(obj, tuple):
        return tuple(json_serialize_numpy(item) for item in obj)
    else:
        return obj


GENERATOR_NAME = "kouchou-ai-analysis-core"


def generator_info() -> dict[str, str]:
    """結果 JSON の generator に入れる、書いたプログラムの名前・版と書いた時刻（UTC）を返す。

    時刻はパイプラインの開始ではなく、この集計が結果を書いた時。ラベル編集などで集計をやり直すと更新される。
    """
    # パッケージの初期化が steps を読み込むので、循環を避けて呼ばれた時に読む
    from analysis_core import __version__

    return {
        "name": GENERATOR_NAME,
        "version": __version__,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


_NON_PUBLIC_CONFIG_KEYS = {"user_api_key", "error_stack_trace"}


def _public_config(obj: Any) -> Any:
    """hierarchical_result.json に書き出す config から非公開のキーを再帰的に除く。

    hierarchical_result.json は公開 API・静的エクスポート・Blob 同期でそのまま配布されるため、
    ユーザー入力の API キー、サーバー内部パス（`_` 始まりのランタイムキー）、
    前回 status に含まれうるスタックトレースを残さない。
    """
    if isinstance(obj, dict):
        return {
            k: _public_config(v)
            for k, v in obj.items()
            if not (isinstance(k, str) and (k.startswith("_") or k in _NON_PUBLIC_CONFIG_KEYS))
        }
    # tuple も JSON では配列になるので、中の dict を同じく除く（書き出しは list で同じ形になる）
    if isinstance(obj, (list, tuple)):
        return [_public_config(item) for item in obj]
    return obj


class Argument(CommentReferences):
    arg_id: str
    argument: str
    x: float
    y: float
    p: float
    cluster_ids: list[str]
    attributes: dict[str, str | float] | None
    url: str | None


class Cluster(TypedDict):
    level: int
    id: str
    label: str
    takeaway: str
    value: int
    parent: str
    density_rank_percentile: float | None


def hierarchical_aggregation(config) -> bool:
    """Generate the final JSON output file.

    Config should contain:
        - output_dir: output directory name
        - input: input file name (without .csv extension)
        - pipeline_dir: (optional) base directory for pipeline operations
    """
    # 結果ファイルに残す設定も、新しい名前にそろえる
    config = {**config, "hierarchical_aggregation": rename_old_aggregation_options(config["hierarchical_aggregation"])}
    try:
        # Get base directories from config
        output_base_dir = config.get("_output_base_dir", "outputs")
        input_base_dir = config.get("_input_base_dir", "inputs")

        path = f"{output_base_dir}/{config['output_dir']}/hierarchical_result.json"
        results = {
            "arguments": [],
            "clusters": [],
            "comments": {},
            "propertyMap": {},
            "translations": {},
            "overview": "",
            "config": _public_config(config),
        }

        comments = read_input_csv(f"{input_base_dir}/{config['input']}.csv")
        validate_input_attribute_collisions(comments.columns, configured_opinion_attributes(config))

        arguments = pl.read_csv(f"{output_base_dir}/{config['output_dir']}/args.csv")
        arg_num = len(arguments)
        # comment-id は入力CSVの値そのもの（"001" など）なので、型推論で数値化させない
        # 古い extraction は同じ回答の中で同じ文面が繰り返されると同じ行を重複して書いていた。
        # そのまま join すると final_result_with_comments.csv の行が二重になるので、完全一致の行だけ落とす。
        relation_df = pl.read_csv(
            f"{output_base_dir}/{config['output_dir']}/relations.csv", schema_overrides={"comment-id": pl.Utf8}
        ).unique(maintain_order=True)
        clusters = read_clusters(f"{output_base_dir}/{config['output_dir']}/hierarchical_clusters.csv")
        labels = read_merge_labels(f"{output_base_dir}/{config['output_dir']}/hierarchical_merge_labels.csv")

        hidden_values = _hidden_values_by_column(comments, config["hierarchical_aggregation"][HIDE_COMMENTS_OPTION])

        results["arguments"] = _build_arguments(clusters, comments, relation_df, config)
        # 無効化した後に前回の分類結果が残っていても混ぜない
        if config.get("opinion_classification", {}).get("enabled", False):
            _merge_opinion_classifications(
                results["arguments"],
                f"{output_base_dir}/{config['output_dir']}/opinion_classifications.csv",
                comments.columns,
            )
        if config.get("opinion_stance", {}).get("enabled", False):
            _merge_opinion_scores(
                results["arguments"],
                f"{output_base_dir}/{config['output_dir']}/opinion_stances.csv",
                OPINION_SCORE_ATTRIBUTES["opinion_stance"],
            )
        if config.get("opinion_novelty", {}).get("enabled", False):
            _merge_opinion_scores(
                results["arguments"],
                f"{output_base_dir}/{config['output_dir']}/opinion_novelty.csv",
                OPINION_SCORE_ATTRIBUTES["opinion_novelty"],
            )
        results["clusters"] = _build_cluster_value(labels, arg_num)

        # 元コメント本文は、レポート作成者が「公開してよい」と明示した場合だけ公開 JSON に入れる。
        # 入力 CSV には引用・再頒布が許されないコメントが混ざりうるため、既定では件数だけを出す。
        if config.get("enable_original_comments") is True:
            results["comments"] = _build_comments_value(comments, relation_df, hidden_values)
        results["comment_num"] = len(comments)
        # 本文を隠す条件に使った列は、どの意見が当たるかが分かってしまうので載せない
        results["propertyMap"] = _build_property_map(arguments, hidden_values, config)

        with open(f"{output_base_dir}/{config['output_dir']}/hierarchical_overview.txt", encoding="utf-8") as f:
            overview = f.read()
        print("overview")
        print(overview)
        results["overview"] = overview

        # Convert non-serializable NumPy types to native Python types
        # （dict を作り直すので、以降 results["config"] を書き換えても呼び出し元の config は変わらない）
        results = json_serialize_numpy(results)
        # TODO: サンプリングロジックを実装したいが、現状は全件抽出
        results["config"]["intro"] = create_custom_intro(config)
        # 訳は原文（ラベル・概要・イントロなど）が確定してから、それに合うものだけを入れる
        results["translations"] = _build_translations(config, results)
        results["generator"] = generator_info()

        # 公開 API が読み続けるファイルなので、一時ファイルに書いてから差し替え、1 回で書き終える。
        # 公開用のホワイトリスト版 public_result.json も同じ場所に書く（analysis_core.public_result）
        write_result_files(path, results)
        if config["is_pubcom"]:
            add_original_comments(labels, arguments, relation_df, clusters, config)
            write_comments_without_opinions(comments, relation_df, config)
        return True
    except Exception as e:
        print("error")
        print(e)
        # 握り潰すと engine が成功扱いし、欠損/古い hierarchical_result.json のまま
        # ready になる。失敗は呼び出し元へ伝播させる。
        raise


def create_custom_intro(config) -> str:
    """hierarchical_result.json の config.intro に入れる、件数とモデルを添えた調査概要を返す"""
    output_base_dir = config.get("_output_base_dir", "outputs")
    input_base_dir = config.get("_input_base_dir", "inputs")

    dataset = config["output_dir"]
    args_path = f"{output_base_dir}/{dataset}/args.csv"
    comments = read_input_csv(f"{input_base_dir}/{config['input']}.csv")

    input_count = len(comments)
    args_count = len(pl.read_csv(args_path))
    # extraction と同じく、空・空白のみのコメントを除いてから選んだ件数を表示する
    non_empty = filter_empty_comments(comments)
    non_empty_num = len(non_empty)
    processed_num = len(_analyzed_comments(non_empty, config))

    print(f"Input count: {input_count}")
    print(f"Args count: {args_count}")

    # LLMプロバイダーとモデル名の判定
    def get_llm_provider_display():
        # configからプロバイダー情報を取得（優先）
        provider = config.get("provider", "openai")
        model = config.get("model", "unknown")

        # Azure は config のモデル名（管理画面の固定値 azure-server など）ではなく、サーバーに設定した
        # デプロイを使う。使っていないモデル名や内部値を公開される文に載せない
        if provider == "azure":
            return "Azure OpenAI API（サーバー設定のモデル）"

        # プロバイダー名をマッピング
        provider_names = {
            "openai": "OpenAI API",
            "gemini": "Google Gemini API",
            "openrouter": "OpenRouter API",
            "anthropic": "Anthropic API",
            "local": "Local LLM",
        }

        provider_name = provider_names.get(provider, f"{provider} API")
        return f"{provider_name} ({model})"

    llm_provider = get_llm_provider_display()

    base_custom_intro = """{intro}
分析対象となったデータの件数は{processed_num}件で、これらのデータに対して{llm_provider}を用いて{args_count}件の意見（議論）を抽出し、クラスタリングを行った。
"""

    intro = config["intro"]
    custom_intro = base_custom_intro.format(
        intro=intro, processed_num=processed_num, args_count=args_count, llm_provider=llm_provider
    )
    if processed_num < non_empty_num:
        # 一部だけの結果を、全体の結果と受け取られないようにする
        how = "の先頭" if config["extraction"].get("sample_seed") is None else "から無作為に選んだ"
        custom_intro += f"これは、空でない回答{non_empty_num}件{how}{processed_num}件だけの結果です。\n"
    return custom_intro


def _analyzed_comments(non_empty_comments: pl.DataFrame, config: dict) -> pl.DataFrame:
    """空でない回答のうち、抽出で分析したものを返す（選び方は extraction と同じ）。"""
    options = config["extraction"]
    return select_comments(non_empty_comments, options["limit"], options.get("sample_seed"))


def add_original_comments(labels, arguments, relation_df, clusters, config):
    output_base_dir = config.get("_output_base_dir", "outputs")
    input_base_dir = config.get("_input_base_dir", "inputs")

    # 大カテゴリ（cluster-level-1）に該当するラベルだけ抽出
    labels_lv1 = (
        labels.filter(pl.col("level") == 1)
        .select(["id", "label"])
        .rename({"id": "cluster-level-1-id", "label": "category_label"})
    )

    # arguments と clusters をマージ（カテゴリ情報付与）
    merged = arguments.join(clusters.select(["arg-id", "cluster-level-1-id"]), on="arg-id").join(
        labels_lv1, on="cluster-level-1-id", how="left"
    )

    # relation_df と結合
    merged = merged.join(relation_df, on="arg-id", how="left")

    # 元コメント取得
    comments = read_input_csv(f"{input_base_dir}/{config['input']}.csv")
    comments = comments.with_columns(pl.col("comment-id").cast(pl.Utf8))
    merged = merged.with_columns(pl.col("comment-id").cast(pl.Utf8))

    # 元コメント本文などとマージ
    final_df = merged.join(comments, on="comment-id", how="left")

    # 必要カラムのみ整形
    final_cols = ["comment-id", "comment-body", "arg-id", "argument", "cluster-level-1-id", "category_label"]

    # 基本カラム
    for col in ["x", "y", "source", "url"]:
        if col in comments.columns:
            final_cols.append(col)

    # 属性カラムを追加
    attribute_columns = []
    for col in comments.columns:
        # attributeプレフィックスが付いたカラムを探す
        if col.startswith("attribute_"):
            attribute_columns.append(col)
            final_cols.append(col)

    print(f"属性カラム検出: {attribute_columns}")

    # 必要なカラムだけ選択
    final_df = final_df.select(final_cols)
    final_df = final_df.rename(
        {
            "cluster-level-1-id": "category_id",
            "category_label": "category",
            "arg-id": "arg_id",
            "argument": "argument",
            "comment-body": "original-comment",
        }
    )

    # 回答者が書いた本文・属性などを表計算ソフトで開いたときに数式として実行させない
    final_df = _neutralize_spreadsheet_formulas(final_df)

    # 保存
    with atomic_output_path(f"{output_base_dir}/{config['output_dir']}/final_result_with_comments.csv") as tmp_path:
        final_df.write_csv(tmp_path)


COMMENTS_WITHOUT_OPINIONS_FILENAME = "comments_without_opinions.csv"


def write_comments_without_opinions(comments: pl.DataFrame, relation_df: pl.DataFrame, config: dict) -> None:
    """意見が 1 件も結び付かなかった入力行を、理由を付けて comments_without_opinions.csv に書き出す。

    final_result_with_comments.csv は意見を起点に作るので、意見の無い行は出てこない。人が見落としを確かめられるよう、
    0 件でもヘッダだけのファイルを書く（書かないと、前回の結果が残ったり、確かめていないのか無いのかが分からない）。
    """
    output_base_dir = config.get("_output_base_dir", "outputs")

    non_empty = filter_empty_comments(comments)
    non_empty_ids = set(non_empty["comment-id"].to_list())
    analyzed_ids = set(_analyzed_comments(non_empty, config)["comment-id"].to_list())
    blocked_ids = _blocked_comment_ids(extraction_diagnostics_path(output_base_dir, config["output_dir"]))

    def reason(comment_id: str | None) -> str:
        if comment_id not in non_empty_ids:
            return "本文が空"
        if comment_id not in analyzed_ids:
            return "件数の上限により対象外"
        if comment_id in blocked_ids:
            return "コンテンツフィルタにより除外"
        return "要確認：意見が取り出されなかった"

    ids_with_opinions = set(relation_df["comment-id"].to_list())
    without_opinions = comments.filter(
        pl.Series([comment_id not in ids_with_opinions for comment_id in comments["comment-id"]], dtype=pl.Boolean)
    )
    reasons = pl.Series("reason", [reason(comment_id) for comment_id in without_opinions["comment-id"]], dtype=pl.Utf8)
    optional_columns = [c for c in ["source", "url"] if c in comments.columns]
    optional_columns += [c for c in comments.columns if c.startswith("attribute_")]
    result = without_opinions.select(
        "comment-id", pl.col("comment-body").alias("original-comment"), reasons, *optional_columns
    )

    # 回答者が書いた値を、表計算ソフトで開いたときに数式として実行させない
    result = _neutralize_spreadsheet_formulas(result)
    path = f"{output_base_dir}/{config['output_dir']}/{COMMENTS_WITHOUT_OPINIONS_FILENAME}"
    with atomic_output_path(path) as tmp_path:
        result.write_csv(tmp_path)

    needs_check = sum(value.startswith("要確認") for value in reasons)
    if needs_check:
        logging.warning(
            "意見が 1 件も取り出されなかった回答が %d件あります。%s で確かめてください。",
            needs_check,
            COMMENTS_WITHOUT_OPINIONS_FILENAME,
        )


def _blocked_comment_ids(diagnostics_path: Path) -> set[str | None]:
    """抽出診断から、コンテンツフィルタに止められた回答の ID を読む。診断が削除されていれば空を返す。"""
    if not diagnostics_path.exists():
        return set()
    with open(diagnostics_path, encoding="utf-8") as f:
        records = [json.loads(line) for line in f]
    return {record["comment_id"] for record in records if record["status"] == "blocked"}


# 表計算ソフトが数式の始まりとして扱う文字（OWASP「CSV Injection」の一覧に合わせ、全角の ＝ ＋ － ＠ も含める）
_SPREADSHEET_FORMULA_PATTERN = r"^[=+\-@\t\r\n＝＋－＠]"
# 式になりえない値は書き換えない。ただの数（-1・+81・-0.5・-1.・-.5・-1e-05 など）と、記号だけの値
# （アンケートの無回答の「-」など）。数式として読まれても参照や関数を含まないため
_NOT_A_FORMULA_PATTERN = r"^(?:[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[=+\-@＝＋－＠]+)$"


def _neutralize_spreadsheet_formulas(df: pl.DataFrame) -> pl.DataFrame:
    """文字列の列で、数式の始まりの文字で始まる値の先頭に ' を付けて文字列として扱わせる。"""
    return df.with_columns(
        pl.when(
            pl.col(name).str.contains(_SPREADSHEET_FORMULA_PATTERN) & ~pl.col(name).str.contains(_NOT_A_FORMULA_PATTERN)
        )
        .then(pl.lit("'") + pl.col(name))
        .otherwise(pl.col(name))
        .alias(name)
        for name, dtype in df.schema.items()
        if dtype == pl.String
    )


def _build_arguments(
    clusters: pl.DataFrame, comments: pl.DataFrame, relation_df: pl.DataFrame, config: dict
) -> list[Argument]:
    """
    Build the arguments list including attribute information from original comments

    Args:
        clusters: DataFrame containing cluster information for each argument
        comments: DataFrame containing original comments with attribute columns
        relation_df: DataFrame relating arguments to original comments
        config: Configuration dictionary containing enable_source_link setting
    """
    cluster_columns = [col for col in clusters.columns if col.startswith("cluster-level-") and "id" in col]

    # Prepare for merging with original comments to get attributes
    comments_copy = comments.with_columns(pl.col("comment-id").cast(pl.Utf8))

    # relations.csv の各行は1つの出典。最初の出典は旧形式の代表として保持する。
    comment_ids_by_arg: dict[str, dict[str, None]] = {}
    if "comment-id" in relation_df.columns:
        for arg_id, comment_id in relation_df.select("arg-id", pl.col("comment-id").cast(pl.Utf8)).iter_rows():
            if comment_id:
                comment_ids_by_arg.setdefault(str(arg_id), {})[comment_id] = None

    # Find attribute columns in comments dataframe
    attribute_columns = [col for col in comments.columns if col.startswith("attribute_")]
    print(f"属性カラム検出: {attribute_columns}")

    # Build comments lookup
    comments_lookup = {row["comment-id"]: row for row in comments_copy.iter_rows(named=True)}

    arguments: list[Argument] = []
    for row in clusters.iter_rows(named=True):
        cluster_ids = ["0"]
        for cluster_column in cluster_columns:
            cluster_ids.append(str(row[cluster_column]))  # Convert to string to ensure serializable

        # Create base argument
        arg_id = str(row["arg-id"])
        sources = comment_source_fields(comment_ids_by_arg.get(arg_id, ()))
        argument: Argument = {
            "arg_id": arg_id,
            "argument": str(row["argument"]),
            **sources,
            "x": float(row["x"]),  # Convert to native float
            "y": float(row["y"]),  # Convert to native float
            "p": 0,  # NOTE: 一旦全部0でいれる
            "cluster_ids": cluster_ids,
            "attributes": None,
            "url": None,
        }

        # Add attributes and URL if available
        comment_id = sources["comment_id"]
        if comment_id:
            comment_row = comments_lookup.get(comment_id)

            if comment_row is not None:
                # Add URL if available and enabled
                if config.get("enable_source_link", False) and "url" in comment_row and comment_row["url"] is not None:
                    argument["url"] = str(comment_row["url"])

                # Add attributes if available
                if attribute_columns:
                    attributes = {}
                    for attr_col in attribute_columns:
                        # Remove "attribute_" prefix for cleaner attribute names
                        attr_name = attr_col[len("attribute_") :]
                        # Convert potential numpy types to Python native types
                        attr_value = comment_row.get(attr_col, None)
                        if attr_value is not None:
                            if isinstance(attr_value, np.integer):
                                attr_value = int(attr_value)
                            elif isinstance(attr_value, np.floating):
                                attr_value = float(attr_value)
                            elif isinstance(attr_value, np.ndarray):
                                attr_value = attr_value.tolist()
                        attributes[attr_name] = attr_value

                    # Only add non-empty attributes
                    if any(v is not None for v in attributes.values()):
                        argument["attributes"] = attributes

        arguments.append(argument)
    return arguments


def _merge_opinion_classifications(arguments: list[Argument], path: str, input_columns: Collection[str] = ()) -> int:
    """Attach opinion classification labels (yes/no per label) to ``arguments[].attributes``.

    The labels come from the optional ``opinion_classification`` step. They are added
    next to any comment-level ``attribute_*`` values so the viewer's attribute filter
    can use them without further changes. Returns the number of arguments updated.
    """
    if not os.path.exists(path):
        return 0

    classifications = pl.read_csv(path, infer_schema_length=0)
    label_columns = [col for col in classifications.columns if col != "arg-id"]
    if not label_columns:
        return 0
    # 再集計で再利用する CSV には、現在の設定にない以前のラベル ID が残っていることがある。
    validate_input_attribute_collisions(input_columns, dict.fromkeys(label_columns, "opinion_classification"))
    lookup = {
        str(row["arg-id"]): {col: row[col] for col in label_columns} for row in classifications.iter_rows(named=True)
    }

    updated = 0
    for argument in arguments:
        labels = lookup.get(argument["arg_id"])
        if labels is None:
            continue
        attributes = dict(argument["attributes"] or {})
        attributes.update(labels)
        argument["attributes"] = attributes
        updated += 1

    print(f"意見分類ラベルを付与: {updated}/{len(arguments)}件 ({', '.join(label_columns)})")
    return updated


def _merge_opinion_scores(arguments: list[Argument], path: str, column: str) -> int:
    """Attach one numeric per-opinion score (``stance_score`` / ``novelty_score``) to ``arguments[].attributes``.

    The scores come from the optional ``opinion_stance`` / ``opinion_novelty`` steps. Empty values
    (e.g. a stance that could not be judged) are left out so the viewer's numeric range filter
    only sees real numbers. Returns the number of arguments updated.
    """
    if not os.path.exists(path):
        return 0

    scores = pl.read_csv(path, infer_schema_length=0)
    if column not in scores.columns:
        return 0
    lookup: dict[str, float] = {}
    for row in scores.iter_rows(named=True):
        value = row[column]
        if value is None or str(value).strip() == "":
            continue
        lookup[str(row["arg-id"])] = float(value)

    updated = 0
    for argument in arguments:
        score = lookup.get(argument["arg_id"])
        if score is None:
            continue
        attributes = dict(argument["attributes"] or {})
        attributes[column] = score
        argument["attributes"] = attributes
        updated += 1

    print(f"意見スコアを付与: {updated}/{len(arguments)}件 ({column})")
    return updated


def read_clusters(path) -> pl.DataFrame:
    """hierarchical_clusters.csv を読む。クラスタ id の列は文字列のまま読む。

    llm_grouping の指定カテゴリは利用者が付けた id をそのまま使う。型推論で数値にすると
    "00" や "-0" が 0 → "0"（root の id）に化け、"01" と "1" も同じ id になる。
    """
    columns = pl.read_csv(path, n_rows=0).columns
    id_columns = {col: pl.Utf8 for col in columns if col.startswith("cluster-level-") and col.endswith("-id")}
    return pl.read_csv(path, schema_overrides=id_columns)


def read_merge_labels(path) -> pl.DataFrame:
    """hierarchical_merge_labels.csv を読む。

    管理画面のラベル編集（apps/api の ClusterRepository.update_csv）は csv モジュールで全行を書き直すので、
    空の label / description は引用符なしの空欄になる。polars の既定ではこれが null になり、
    公開 JSON に文字列 'None' が出てしまうため、空欄は空文字列として読む。
    read_csv の missing_utf8_is_empty_string は polars 2 で無くなったので、読んだ後に null を空文字列にする。
    """
    # id / parent も文字列のまま読む（read_clusters と同じ理由）
    labels = pl.read_csv(
        path, schema_overrides={"id": pl.Utf8, "parent": pl.Utf8, "label": pl.Utf8, "description": pl.Utf8}
    )
    return labels.with_columns(pl.col("label", "description").fill_null(""))


def _text_or_empty(value) -> str:
    return "" if value is None else str(value)


def _build_cluster_value(melted_labels: pl.DataFrame, total_num: int) -> list[Cluster]:
    results: list[Cluster] = [
        Cluster(
            level=0,
            id="0",
            label="全体",
            takeaway="",
            value=int(total_num),  # Convert to native int
            parent="",
            density_rank_percentile=0,
        )
    ]

    for melted_label in melted_labels.iter_rows(named=True):
        # Convert potential NumPy types to native Python types
        level = (
            int(melted_label["level"]) if isinstance(melted_label["level"], int | np.integer) else melted_label["level"]
        )
        cluster_id = str(melted_label["id"])
        label = _text_or_empty(melted_label["label"])
        takeaway = _text_or_empty(melted_label["description"])
        value = (
            int(melted_label["value"]) if isinstance(melted_label["value"], int | np.integer) else melted_label["value"]
        )
        parent = str(melted_label.get("parent", "全体"))

        # Handle density_rank_percentile which might be None or a numeric value
        density_rank = melted_label.get("density_rank_percentile")
        if density_rank is not None:
            if isinstance(density_rank, float | np.floating):
                density_rank = float(density_rank)
            elif isinstance(density_rank, int | np.integer):
                density_rank = int(density_rank)

        cluster_value = Cluster(
            level=level,
            id=cluster_id,
            label=label,
            takeaway=takeaway,
            value=value,
            parent=parent,
            density_rank_percentile=density_rank,
        )
        results.append(cluster_value)
    return results


def _as_number(text: str) -> Decimal | None:
    try:
        number = Decimal(text.strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _matches_hidden_value(cell: str | None, hidden: Any) -> bool:
    """入力 CSV の値（全列を文字列で読み、空欄は None）が、設定ファイルに書いた隠す値に当たるか。

    数値で書いた値は数として比べる（10 は "10"・"10.0"・"010" に当たる）。文字列で書いた値は完全一致で比べる。
    """
    text = cell or ""
    if hidden is None:
        return text == ""
    if isinstance(hidden, bool):
        return text.strip().lower() == str(hidden).lower()
    if isinstance(hidden, int | float):
        number = _as_number(text)
        return number is not None and number == _as_number(str(hidden))
    return text == str(hidden)


def _hidden_values_by_column(
    comments: pl.DataFrame, hide_original_comments_where: dict[str, Any] | None
) -> dict[str, set[str | None]]:
    """hide_original_comments_where を「列名 → 本文を隠す CSV の値の集合」に直す。

    入力 CSV に無い列は、何も隠さずに公開しないようエラーにする。1 件も当たらない値は、
    別のデータと共通の設定ならありうるので、警告に留める。
    """
    hide_original_comments_where = hide_original_comments_where or {}
    missing = [column for column in hide_original_comments_where if column not in comments.columns]
    if missing:
        raise ValueError(f"hide_original_comments_where に指定した列 {missing} が入力 CSV にありません。列: {comments.columns}")
    hidden_cells: dict[str, set[str | None]] = {}
    for column, values in hide_original_comments_where.items():
        cells = comments[column].unique().to_list()
        hidden_cells[column] = set()
        for value in values if isinstance(values, list) else [values]:
            matched = {cell for cell in cells if _matches_hidden_value(cell, value)}
            if not matched:
                logging.warning(
                    "hide_original_comments_where の %s に指定した値 %r に当たるコメントは 1 件もありません。"
                    "書き方が入力 CSV と合っているか確かめてください。",
                    column,
                    value,
                )
            hidden_cells[column] |= matched
    return hidden_cells


def _build_comments_value(
    comments: pl.DataFrame,
    relation_df: pl.DataFrame,
    hidden_values: dict[str, set[str | None]],
) -> dict[str, dict[str, str]]:
    """公開 JSON の comments（comment-id → 元コメント本文）を組み立てる。

    - 意見（argument）に紐づいたコメントだけを入れる。抽出で意見が出なかったコメントは公開しない
    - comment-id は入力 CSV の文字列のまま使う（"001" のような先頭ゼロや数値精度外の ID を崩さない）
    - hide_original_comments_where で非公開にした属性値を持つコメントは、本文も出さない
    """
    comment_dict: dict[str, dict[str, str]] = {}
    if "comment-id" not in relation_df.columns:
        return comment_dict
    useful_comment_ids = set(relation_df.with_columns(pl.col("comment-id").cast(pl.Utf8))["comment-id"].to_list())
    comments_copy = comments.with_columns(pl.col("comment-id").cast(pl.Utf8))
    for row in comments_copy.iter_rows(named=True):
        comment_id = row["comment-id"]
        if comment_id not in useful_comment_ids:
            continue
        if any(row[column] in values for column, values in hidden_values.items()):
            continue
        body = row.get("comment-body")
        if body is None:
            continue
        comment_dict[str(comment_id)] = {"comment": str(body)}

    return comment_dict


def _build_translations(config, results):
    """出力ディレクトリの translations.json から、今の原文に合う訳を取り出す。

    kouchou-translate は訳を translations.json にも残す。集計は hierarchical_result.json を毎回作り直すので、
    ここで読み直さないと、編集後の再集計で訳が消える。原文が変わった項目の訳は fresh_translations が落とす。
    """
    output_base_dir = config.get("_output_base_dir", "outputs")
    path = f"{output_base_dir}/{config['output_dir']}/{TRANSLATIONS_FILENAME}"

    languages = list(config.get("translation", {}).get("languages", []))
    if not os.path.exists(path):
        if len(languages) > 0:
            raise FileNotFoundError(f"config.translation.languages is set but {path} does not exist")
        return {}
    with open(path, encoding="utf-8") as f:
        stored = json.load(f)
    if not isinstance(stored, dict):
        return {}
    return fresh_translations(stored, results)


def _build_property_map(
    arguments: pl.DataFrame, hidden_columns: Collection[str], config: dict
) -> dict[str, dict[str, str]]:
    property_columns = [column for column in config["extraction"]["categories"] if column not in hidden_columns]
    property_map = defaultdict(dict)

    # 指定された property_columns が arguments に存在するかチェック
    missing_cols = [col for col in property_columns if col not in arguments.columns]
    if missing_cols:
        raise ValueError(
            f"指定されたカラム {missing_cols} が args.csv に存在しません。"
            "設定ファイルの extraction.categories から該当カラムを取り除いてください。"
        )

    for row in arguments.iter_rows(named=True):
        arg_id = row["arg-id"]
        for prop in property_columns:
            value = row[prop]

            # Convert NumPy types to Python native types
            if value is not None:
                if isinstance(value, np.integer):
                    value = int(value)
                elif isinstance(value, np.floating):
                    value = float(value)
                elif isinstance(value, np.ndarray):
                    value = value.tolist()
                else:
                    # Convert any other types to string to ensure serialization
                    try:
                        value = str(value)
                    except Exception as e:
                        print(f"Error converting value to string: {e}")
                        value = None

            # Make sure arg_id is string
            str_arg_id = str(arg_id)
            property_map[prop][str_arg_id] = value

    return property_map
