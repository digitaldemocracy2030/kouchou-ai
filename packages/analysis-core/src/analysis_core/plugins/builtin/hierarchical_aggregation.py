"""
Hierarchical aggregation step plugin.

Aggregates all results into a final JSON output file.
"""

from typing import Any

from analysis_core.config import HIDE_COMMENTS_OPTION, rename_old_aggregation_options
from analysis_core.plugin import (
    StepContext,
    StepInputs,
    StepOutputs,
    step_plugin,
)
from analysis_core.plugins.builtin._legacy_config import build_legacy_runtime_config


@step_plugin(
    id="analysis.hierarchical_aggregation",
    version="1.0.0",
    name="Hierarchical Aggregation",
    description="Aggregate all results into a final JSON output file",
    inputs=["arguments", "clusters", "merge_labels", "overview"],
    outputs=["result", "public_result"],
    use_llm=False,
)
def hierarchical_aggregation_plugin(
    ctx: StepContext,
    inputs: StepInputs,
    config: dict[str, Any],
) -> StepOutputs:
    """
    Aggregate all analysis results into final output.

    Combines arguments, clusters, labels, and overview into a
    structured JSON file ready for visualization.

    Config options:
        - hide_original_comments_where: Column values whose original comment bodies are not published
    """
    from analysis_core.steps.hierarchical_aggregation import (
        hierarchical_aggregation as aggregation_impl,
    )

    step_config = rename_old_aggregation_options(config.get("hierarchical_aggregation", config))

    legacy_config = inputs.config.copy() if inputs.config else {}
    legacy_config.update(
        build_legacy_runtime_config(ctx, inputs, include_input=True)
    )
    legacy_config["hierarchical_aggregation"] = {
        HIDE_COMMENTS_OPTION: step_config.get(HIDE_COMMENTS_OPTION, {}),
    }

    # Ensure required fields exist
    if "extraction" not in legacy_config:
        legacy_config["extraction"] = {"limit": 1000, "categories": {}}
    if "intro" not in legacy_config:
        legacy_config["intro"] = ""
    if "is_pubcom" not in legacy_config:
        legacy_config["is_pubcom"] = False
    if "model" not in legacy_config:
        legacy_config["model"] = ctx.model

    success = aggregation_impl(legacy_config)

    # Use ctx.output_dir which already contains the full path
    return StepOutputs(
        artifacts={
            "result": ctx.output_dir / "hierarchical_result.json",
            "public_result": ctx.output_dir / "public_result.json",
        },
        metadata={
            "success": success,
        },
    )
