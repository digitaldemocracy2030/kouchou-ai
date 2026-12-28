"""
Configuration converter for legacy format compatibility.

This module provides utilities to convert legacy pipeline configurations
to the new workflow-based format while maintaining backwards compatibility.
"""

import inspect
from typing import Any

from analysis_core.config import (
    DEFAULT_CHAT_MODEL,
    HIDE_COMMENTS_OPTION,
    rename_old_aggregation_options,
    validate_clustering_seed,
    validate_sample_seed,
)
from analysis_core.prompts import get_default_prompt
from analysis_core.purpose import apply_purpose_defaults
from analysis_core.workflow import WorkflowDefinition
from analysis_core.workflows import get_workflow_for_mode


def _get_step_source_codes() -> dict[str, str]:
    """Get source code for all step functions."""
    from analysis_core.steps import (
        embedding,
        extraction,
        hierarchical_aggregation,
        hierarchical_clustering,
        hierarchical_initial_labelling,
        hierarchical_merge_labelling,
        hierarchical_overview,
        hierarchical_visualization,
        llm_grouping,
        opinion_classification,
        opinion_novelty,
        opinion_stance,
    )

    step_functions = {
        "extraction": extraction,
        "opinion_classification": opinion_classification,
        "opinion_stance": opinion_stance,
        "embedding": embedding,
        "opinion_novelty": opinion_novelty,
        "hierarchical_clustering": hierarchical_clustering,
        "hierarchical_initial_labelling": hierarchical_initial_labelling,
        "hierarchical_merge_labelling": hierarchical_merge_labelling,
        "hierarchical_overview": hierarchical_overview,
        "hierarchical_aggregation": hierarchical_aggregation,
        "hierarchical_visualization": hierarchical_visualization,
        "llm_grouping": llm_grouping,
    }

    source_codes = {}
    for step_name, func in step_functions.items():
        try:
            source_codes[step_name] = inspect.getsource(func)
        except (OSError, TypeError):
            source_codes[step_name] = f"# Source code for {step_name} unavailable"

    return source_codes


def normalize_config(config: dict[str, Any], include_source_code: bool = True) -> dict[str, Any]:
    """
    Normalize a configuration by filling in defaults.

    Takes a potentially incomplete configuration and fills in
    default values for missing fields, including source code for
    each step (for Analysis screen compatibility).

    Args:
        config: Input configuration (potentially incomplete)
        include_source_code: Whether to include source code for steps
            (default: True for Analysis screen compatibility)

    Returns:
        Complete configuration with all defaults filled in
    """
    # Copy to avoid mutating input
    result = config.copy()
    apply_purpose_defaults(result)

    # Get source codes if needed
    source_codes = _get_step_source_codes() if include_source_code else {}

    # Top-level defaults
    result.setdefault("model", DEFAULT_CHAT_MODEL)
    # キーがあって値が null の config（古い config・埋め込み config 由来）も openai として扱う
    if not result.get("provider"):
        result["provider"] = "openai"
    result.setdefault("analysis_mode", "hierarchical")
    result.setdefault("is_embedded_at_local", False)
    result.setdefault("is_pubcom", False)
    result.setdefault("intro", "")
    result.setdefault("enable_source_link", False)
    result.setdefault("enable_original_comments", False)
    result.setdefault("without_html", True)

    # Extraction defaults
    extraction = result.setdefault("extraction", {})
    extraction.setdefault("limit", 1000)
    extraction.setdefault("sample_seed", None)
    validate_sample_seed(extraction)
    extraction.setdefault("workers", 3)
    extraction.setdefault("prompt", get_default_prompt("extraction") or "")
    extraction.setdefault("model", result["model"])
    extraction.setdefault("properties", [])
    extraction.setdefault("categories", {})
    if "extraction" in source_codes:
        extraction.setdefault("source_code", source_codes["extraction"])

    # Opinion classification defaults (opt-in; costs one LLM call per extracted opinion)
    classification = result.setdefault("opinion_classification", {})
    classification.setdefault("enabled", False)
    classification.setdefault("workers", 1)
    classification.setdefault("prompt", get_default_prompt("opinion_classification") or "")
    classification.setdefault("model", result["model"])
    classification.setdefault("labels", None)
    classification.setdefault("timeout_seconds", None)
    if "opinion_classification" in source_codes:
        classification.setdefault("source_code", source_codes["opinion_classification"])

    # Opinion stance defaults (opt-in; costs one LLM call per extracted opinion)
    stance = result.setdefault("opinion_stance", {})
    stance.setdefault("enabled", False)
    stance.setdefault("workers", 1)
    stance.setdefault("prompt", get_default_prompt("opinion_stance") or "")
    stance.setdefault("model", result["model"])
    stance.setdefault("target", None)
    stance.setdefault("timeout_seconds", None)
    if "opinion_stance" in source_codes:
        stance.setdefault("source_code", source_codes["opinion_stance"])

    # Opinion novelty defaults (opt-in; no LLM, computed from embeddings)
    novelty = result.setdefault("opinion_novelty", {})
    novelty.setdefault("enabled", False)
    novelty.setdefault("method", "knn_distance")
    novelty.setdefault("k", 10)
    novelty.setdefault("seed", 42)
    if "opinion_novelty" in source_codes:
        novelty.setdefault("source_code", source_codes["opinion_novelty"])

    # Embedding defaults
    embedding = result.setdefault("embedding", {})
    embedding.setdefault("model", "text-embedding-3-small")
    if "embedding" in source_codes:
        embedding.setdefault("source_code", source_codes["embedding"])

    # Hierarchical clustering defaults
    clustering = result.setdefault("hierarchical_clustering", {})
    # cluster_nums=None は「auto-calculate」の意味。file パス (from_config ->
    # initialization) は hierarchical_specs.json から None を入れるので、dict パス
    # (from_dict -> normalize_config) でも同じ既定を入れ、workflow engine が
    # ${config.hierarchical_clustering.cluster_nums} を解決できるようにする。
    clustering.setdefault("cluster_nums", None)
    clustering["random_seed"] = validate_clustering_seed(clustering.get("random_seed"), "hierarchical_clustering")
    if "hierarchical_clustering" in source_codes:
        clustering.setdefault("source_code", source_codes["hierarchical_clustering"])

    # LLM grouping defaults
    llm_grouping = result.setdefault("llm_grouping", {})
    llm_grouping.setdefault("group_count", None)
    llm_grouping["random_seed"] = validate_clustering_seed(llm_grouping.get("random_seed"), "llm_grouping")
    llm_grouping.setdefault("discovery_sample_size", 200)
    llm_grouping.setdefault("assignment_batch_size", 25)
    llm_grouping.setdefault("use_all_arguments", False)
    llm_grouping.setdefault("workers", 1)
    if not llm_grouping.get("discovery_prompt"):
        llm_grouping["discovery_prompt"] = get_default_prompt("llm_grouping_discovery") or ""
    if not llm_grouping.get("assignment_prompt"):
        llm_grouping["assignment_prompt"] = get_default_prompt("llm_grouping_assignment") or ""
    llm_grouping.setdefault("model", result["model"])
    if "llm_grouping" in source_codes:
        llm_grouping.setdefault("source_code", source_codes["llm_grouping"])

    # Initial labelling defaults
    initial_labelling = result.setdefault("hierarchical_initial_labelling", {})
    initial_labelling.setdefault("sampling_num", 10)
    initial_labelling.setdefault("prompt", get_default_prompt("hierarchical_initial_labelling") or "")
    initial_labelling.setdefault("model", result["model"])
    initial_labelling.setdefault("workers", 3)
    if "hierarchical_initial_labelling" in source_codes:
        initial_labelling.setdefault("source_code", source_codes["hierarchical_initial_labelling"])

    # Merge labelling defaults
    merge_labelling = result.setdefault("hierarchical_merge_labelling", {})
    merge_labelling.setdefault("sampling_num", 10)
    merge_labelling.setdefault("prompt", get_default_prompt("hierarchical_merge_labelling") or "")
    merge_labelling.setdefault("model", result["model"])
    merge_labelling.setdefault("workers", 3)
    if "hierarchical_merge_labelling" in source_codes:
        merge_labelling.setdefault("source_code", source_codes["hierarchical_merge_labelling"])

    # Overview defaults
    overview = result.setdefault("hierarchical_overview", {})
    overview.setdefault("prompt", get_default_prompt("hierarchical_overview") or "")
    overview.setdefault("model", result["model"])
    if "hierarchical_overview" in source_codes:
        overview.setdefault("source_code", source_codes["hierarchical_overview"])

    # Aggregation defaults
    aggregation = rename_old_aggregation_options(result.get("hierarchical_aggregation", {}))
    result["hierarchical_aggregation"] = aggregation
    aggregation.setdefault(HIDE_COMMENTS_OPTION, {})
    if "hierarchical_aggregation" in source_codes:
        aggregation.setdefault("source_code", source_codes["hierarchical_aggregation"])

    # Visualization defaults
    visualization = result.setdefault("hierarchical_visualization", {})
    if "hierarchical_visualization" in source_codes:
        visualization.setdefault("source_code", source_codes["hierarchical_visualization"])

    return result


def convert_legacy_config(
    legacy_config: dict[str, Any],
) -> tuple[WorkflowDefinition, dict[str, Any]]:
    """
    Convert a legacy configuration to the new workflow format.

    Takes a configuration in the old format and returns a tuple of
    (workflow_definition, normalized_config).

    Args:
        legacy_config: Configuration in the legacy format

    Returns:
        Tuple of (workflow_definition, normalized_config)
    """
    # Normalize the config first
    normalized = normalize_config(legacy_config)

    workflow = get_workflow_for_mode(normalized.get("analysis_mode", "hierarchical"))

    return workflow, normalized


def create_step_context_from_config(
    config: dict[str, Any],
    output_dir: str | None = None,
    input_dir: str = "inputs",
    output_base_dir: str = "outputs",
):
    """
    Create a StepContext from a legacy configuration.

    Args:
        config: Normalized configuration
        output_dir: Output directory name (defaults to config["output_dir"])
        input_dir: Base input directory
        output_base_dir: Base output directory

    Returns:
        StepContext for workflow execution
    """
    from pathlib import Path

    from analysis_core.core.orchestration import resolve_user_api_key
    from analysis_core.plugin import StepContext

    dataset = output_dir or config.get("output_dir", config.get("name", "analysis"))

    return StepContext(
        output_dir=Path(output_base_dir) / dataset,
        input_dir=Path(input_dir),
        dataset=dataset,
        provider=config.get("provider") or "openai",
        model=config.get("model", DEFAULT_CHAT_MODEL),
        local_llm_address=config.get("local_llm_address"),
        user_api_key=resolve_user_api_key(config),
    )
