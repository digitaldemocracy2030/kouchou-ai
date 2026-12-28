/**
 * Tests for Plugin Validation System
 */

import fixture from "@/components/dev/viewer-fixture.json";
import type { ReportDisplayConfig, Result } from "@/type";
import { ChartPluginRegistry } from "../registry";
import type { ChartMode, ChartPlugin, ChartPluginManifest } from "../types";
import {
  assertValidation,
  formatValidationResult,
  logValidationWarnings,
  validateChartMode,
  validatePlugin,
  validatePluginManifest,
  validateResultData,
  validateVisualizationConfig,
} from "../validation";

// Mock registry for testing - uses register() which triggers validation
function createMockRegistry(): ChartPluginRegistry {
  const registry = new ChartPluginRegistry();

  // Suppress console output during test setup
  const originalWarn = console.warn;
  const originalDebug = console.debug;
  console.warn = () => {};
  console.debug = () => {};

  // Add mock plugin with modes
  const mockPlugin: ChartPlugin = {
    manifest: {
      id: "mock",
      name: "Mock",
      description: "test",
      version: "1.0.0",
      icon: () => null,
      modes: [
        { id: "scatterAll", label: "All", icon: () => null },
        { id: "treemap", label: "Tree", icon: () => null },
        { id: "hierarchyList", label: "List", icon: () => null },
      ],
    },
    canHandle: () => true,
    render: () => null,
  };

  // Register plugin (this validates, but we suppress output)
  registry.register(mockPlugin);

  // Restore console
  console.warn = originalWarn;
  console.debug = originalDebug;

  return registry;
}

describe("validatePluginManifest", () => {
  it("passes for valid manifest", () => {
    const manifest: ChartPluginManifest = {
      id: "test-plugin",
      name: "Test Plugin",
      description: "A test plugin",
      version: "1.0.0",
      icon: () => null,
      modes: [{ id: "testMode", label: "Test", icon: () => null }],
    };

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(true);
    expect(result.errors).toHaveLength(0);
  });

  it("fails for missing id", () => {
    const manifest = {
      name: "Test",
      description: "test",
      version: "1.0.0",
      icon: () => null,
      modes: [],
    } as unknown as ChartPluginManifest;

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "MANIFEST_MISSING_ID")).toBe(true);
  });

  it("fails for missing name", () => {
    const manifest = {
      id: "test",
      description: "test",
      version: "1.0.0",
      icon: () => null,
      modes: [],
    } as unknown as ChartPluginManifest;

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "MANIFEST_MISSING_NAME")).toBe(true);
  });

  it("warns for non-semver version", () => {
    const manifest: ChartPluginManifest = {
      id: "test",
      name: "Test",
      description: "test",
      version: "v1", // Not semver
      icon: () => null,
      modes: [{ id: "m1", label: "M1", icon: () => null }],
    };

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(true);
    expect(result.warnings.some((e) => e.code === "MANIFEST_INVALID_VERSION_FORMAT")).toBe(true);
  });

  it("fails for missing icon", () => {
    const manifest = {
      id: "test",
      name: "Test",
      description: "test",
      version: "1.0.0",
      modes: [],
    } as unknown as ChartPluginManifest;

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "MANIFEST_MISSING_ICON")).toBe(true);
  });

  it("warns for empty modes array", () => {
    const manifest: ChartPluginManifest = {
      id: "test",
      name: "Test",
      description: "test",
      version: "1.0.0",
      icon: () => null,
      modes: [],
    };

    const result = validatePluginManifest(manifest);
    expect(result.warnings.some((e) => e.code === "MANIFEST_NO_MODES")).toBe(true);
  });

  it("fails for duplicate mode IDs within plugin", () => {
    const manifest: ChartPluginManifest = {
      id: "test",
      name: "Test",
      description: "test",
      version: "1.0.0",
      icon: () => null,
      modes: [
        { id: "duplicate", label: "Mode 1", icon: () => null },
        { id: "duplicate", label: "Mode 2", icon: () => null },
      ],
    };

    const result = validatePluginManifest(manifest);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "MANIFEST_DUPLICATE_MODE_IDS")).toBe(true);
  });
});

describe("validateChartMode", () => {
  it("passes for valid mode", () => {
    const mode: ChartMode = {
      id: "testMode",
      label: "Test Mode",
      icon: () => null,
    };

    const result = validateChartMode(mode, "test-plugin");
    expect(result.valid).toBe(true);
  });

  it("fails for missing id", () => {
    const mode = {
      label: "Test",
      icon: () => null,
    } as unknown as ChartMode;

    const result = validateChartMode(mode, "test-plugin");
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "MODE_MISSING_ID")).toBe(true);
  });

  it("warns for isDisabled without canBeDisabled", () => {
    const mode: ChartMode = {
      id: "test",
      label: "Test",
      icon: () => null,
      isDisabled: () => false,
      // canBeDisabled not set
    };

    const result = validateChartMode(mode, "test-plugin");
    expect(result.warnings.some((e) => e.code === "MODE_ISDISABLED_WITHOUT_FLAG")).toBe(true);
  });

  it("warns for canBeDisabled without isDisabled", () => {
    const mode: ChartMode = {
      id: "test",
      label: "Test",
      icon: () => null,
      canBeDisabled: true,
      // isDisabled not set
    };

    const result = validateChartMode(mode, "test-plugin");
    expect(result.warnings.some((e) => e.code === "MODE_CANBEDISABLED_WITHOUT_ISDISABLED")).toBe(true);
  });
});

describe("validatePlugin", () => {
  it("passes for valid plugin", () => {
    const plugin: ChartPlugin = {
      manifest: {
        id: "test",
        name: "Test",
        description: "test",
        version: "1.0.0",
        icon: () => null,
        modes: [{ id: "testMode", label: "Test", icon: () => null }],
      },
      canHandle: (mode) => mode === "testMode",
      render: () => null,
    };

    const result = validatePlugin(plugin);
    expect(result.valid).toBe(true);
  });

  it("fails when canHandle returns false for declared mode", () => {
    const plugin: ChartPlugin = {
      manifest: {
        id: "test",
        name: "Test",
        description: "test",
        version: "1.0.0",
        icon: () => null,
        modes: [{ id: "testMode", label: "Test", icon: () => null }],
      },
      canHandle: () => false, // Always returns false
      render: () => null,
    };

    const result = validatePlugin(plugin);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "PLUGIN_CANHANDLE_MISMATCH")).toBe(true);
  });

  it("fails when canHandle throws error", () => {
    const plugin: ChartPlugin = {
      manifest: {
        id: "test",
        name: "Test",
        description: "test",
        version: "1.0.0",
        icon: () => null,
        modes: [{ id: "testMode", label: "Test", icon: () => null }],
      },
      canHandle: () => {
        throw new Error("Test error");
      },
      render: () => null,
    };

    const result = validatePlugin(plugin);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "PLUGIN_CANHANDLE_THROWS")).toBe(true);
  });
});

describe("validateVisualizationConfig", () => {
  it("passes for undefined config", () => {
    const registry = createMockRegistry();
    const result = validateVisualizationConfig(undefined, registry);
    expect(result.valid).toBe(true);
  });

  it("passes for valid config", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["scatterAll", "treemap"],
      defaultChart: "scatterAll",
      chartOrder: ["scatterAll", "treemap"],
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.valid).toBe(true);
  });

  it("passes for hierarchyList enabled", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["hierarchyList"],
      defaultChart: "hierarchyList",
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.valid).toBe(true);
  });

  it("fails for unknown chart type in enabledCharts", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["scatterAll", "unknownChart" as never],
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "CONFIG_UNKNOWN_CHART_TYPE")).toBe(true);
  });

  it("fails for defaultChart not in enabledCharts", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["scatterAll"],
      defaultChart: "treemap", // Not in enabledCharts
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.valid).toBe(false);
    expect(result.errors.some((e) => e.code === "CONFIG_DEFAULT_NOT_IN_ENABLED")).toBe(true);
  });

  it("warns for duplicate enabledCharts", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["scatterAll", "scatterAll"],
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.warnings.some((e) => e.code === "CONFIG_DUPLICATE_ENABLED_CHARTS")).toBe(true);
  });

  it("warns for empty enabledCharts", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: [],
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.warnings.some((e) => e.code === "CONFIG_EMPTY_ENABLED_CHARTS")).toBe(true);
  });

  it("warns for missing charts in chartOrder", () => {
    const registry = createMockRegistry();
    const config: ReportDisplayConfig = {
      version: "1.0",
      enabledCharts: ["scatterAll", "treemap"],
      chartOrder: ["scatterAll"], // Missing treemap
    };

    const result = validateVisualizationConfig(config, registry);
    expect(result.warnings.some((e) => e.code === "CONFIG_ENABLED_NOT_IN_ORDER")).toBe(true);
  });
});

describe("validateResultData", () => {
  const baseResult = fixture as unknown as Result;
  it("passes for valid result", () => {
    const result: Result = {
      ...baseResult,
      clusters: [
        { id: "1", level: 1, label: "Test", takeaway: "", value: 10, density_rank_percentile: 0.5, parent: "0" },
      ],
      arguments: [],
    };

    const validation = validateResultData(result);
    expect(validation.valid).toBe(true);
  });

  it("fails for null result", () => {
    const validation = validateResultData(null as unknown as Result);
    expect(validation.valid).toBe(false);
    expect(validation.errors.some((e) => e.code === "RESULT_NULL")).toBe(true);
  });

  it("warns for empty clusters", () => {
    const result: Result = {
      ...baseResult,
      clusters: [],
      arguments: [],
    };

    const validation = validateResultData(result);
    expect(validation.warnings.some((e) => e.code === "RESULT_NO_CLUSTERS")).toBe(true);
  });

  it("fails for cluster missing id", () => {
    const result: Result = {
      ...baseResult,
      clusters: [
        { level: 1, label: "Test", takeaway: "", value: 10, density_rank_percentile: 0.5, parent: "0" } as never,
      ],
      arguments: [],
    };

    const validation = validateResultData(result);
    expect(validation.valid).toBe(false);
    expect(validation.errors.some((e) => e.code === "CLUSTER_MISSING_ID")).toBe(true);
  });
});

describe("formatValidationResult", () => {
  it("returns success message for valid result", () => {
    const result = { valid: true, errors: [], warnings: [] };
    expect(formatValidationResult(result)).toBe("✓ Validation passed");
  });

  it("formats errors and warnings", () => {
    const result = {
      valid: false,
      errors: [{ code: "ERR1", message: "Error 1", severity: "error" as const }],
      warnings: [{ code: "WARN1", message: "Warning 1", severity: "warning" as const }],
    };

    const formatted = formatValidationResult(result);
    expect(formatted).toContain("1 error(s)");
    expect(formatted).toContain("[ERR1] Error 1");
    expect(formatted).toContain("1 warning(s)");
    expect(formatted).toContain("[WARN1] Warning 1");
  });
});

describe("assertValidation", () => {
  it("does not throw for valid result", () => {
    const result = { valid: true, errors: [], warnings: [] };
    expect(() => assertValidation(result, "Test")).not.toThrow();
  });

  it("throws for invalid result", () => {
    const result = {
      valid: false,
      errors: [{ code: "ERR1", message: "Error 1", severity: "error" as const }],
      warnings: [],
    };

    expect(() => assertValidation(result, "Test")).toThrow("Test validation failed");
  });
});

describe("壊れたプラグイン・設定・結果の検出", () => {
  const mode: ChartMode = { id: "m", label: "M", icon: () => null };
  const manifest: ChartPluginManifest = {
    id: "p",
    name: "P",
    description: "",
    version: "1.0.0",
    icon: () => null,
    modes: [mode],
  };
  const codes = (list: { code: string }[]) => list.map((item) => item.code);

  it.each([
    [{ id: 1 }, "MANIFEST_MISSING_ID"],
    [{ name: 1 }, "MANIFEST_MISSING_NAME"],
    [{ version: "" }, "MANIFEST_MISSING_VERSION"],
    [{ version: 1 }, "MANIFEST_MISSING_VERSION"],
    [{ modes: undefined }, "MANIFEST_MODES_NOT_ARRAY"],
  ])("必須項目の欠けたプラグイン定義 %j を誤りにする", (broken, code) => {
    const result = validatePluginManifest({ ...manifest, ...broken } as never);
    expect(result.valid).toBe(false);
    expect(codes(result.errors)).toEqual([code]);
  });

  it.each([
    [{ id: 1 }, "MODE_MISSING_ID"],
    [{ label: "" }, "MODE_MISSING_LABEL"],
    [{ label: 1 }, "MODE_MISSING_LABEL"],
    [{ icon: undefined }, "MODE_MISSING_ICON"],
  ])("壊れた表示 %j は、それを含むプラグイン全体の誤りにする", (broken, code) => {
    const result = validatePluginManifest({ ...manifest, modes: [mode, { ...mode, id: "n", ...broken }] } as never);
    expect(result.valid).toBe(false);
    expect(codes(result.errors)).toEqual([code]);
  });

  it("表示の注意も、プラグイン全体の注意として伝える", () => {
    const result = validatePluginManifest({ ...manifest, modes: [{ ...mode, canBeDisabled: true }] });
    expect(result.valid).toBe(true);
    expect(codes(result.warnings)).toEqual(["MODE_CANBEDISABLED_WITHOUT_ISDISABLED"]);
  });

  it("選べなくする条件がそろった表示には注意を出さない", () => {
    const result = validateChartMode({ ...mode, canBeDisabled: true, isDisabled: () => false }, "p");
    expect(result).toEqual({ valid: true, errors: [], warnings: [] });
  });

  it.each([
    ["10.20.30", []],
    ["v1.0.0", ["MANIFEST_INVALID_VERSION_FORMAT"]],
    ["1.0", ["MANIFEST_INVALID_VERSION_FORMAT"]],
  ])("版 %s の形式", (version, expected) => {
    expect(codes(validatePluginManifest({ ...manifest, version }).warnings)).toEqual(expected);
  });

  it.each([
    [{ canHandle: undefined }, "PLUGIN_CANHANDLE_NOT_FUNCTION"],
    [{ render: undefined }, "PLUGIN_RENDER_NOT_FUNCTION"],
  ])("関数の欠けたプラグイン %j を誤りにする", (broken, code) => {
    const result = validatePlugin({ manifest, canHandle: () => true, render: () => null, ...broken } as never);
    expect(result.valid).toBe(false);
    expect(codes(result.errors)).toEqual([code]);
  });

  it.each([
    [{ enabledCharts: "treemap" }, "CONFIG_ENABLED_CHARTS_NOT_ARRAY"],
    [{ enabledCharts: undefined, defaultChart: "gone" }, "CONFIG_UNKNOWN_DEFAULT_CHART"],
    [{ enabledCharts: ["treemap"], chartOrder: "treemap" }, "CONFIG_CHART_ORDER_NOT_ARRAY"],
  ])("表示設定 %j を誤りにする", (config, code) => {
    const result = validateVisualizationConfig({ version: "1", ...config } as never, createMockRegistry());
    expect(result.valid).toBe(false);
    expect(codes(result.errors)).toEqual([code]);
  });

  it("並び順の未知の表示と、並び順に無い有効な表示を、どれのことか示して注意する", () => {
    const registry = createMockRegistry();
    const check = (chartOrder: string[]) =>
      validateVisualizationConfig(
        { version: "1", enabledCharts: ["scatterAll", "treemap"], chartOrder } as ReportDisplayConfig,
        registry,
      );
    expect(check(["treemap", "scatterAll"])).toEqual({ valid: true, errors: [], warnings: [] });
    const result = check(["gone", "scatterAll"]);
    expect(result.valid).toBe(true);
    expect(result.warnings.map(({ code, context }) => ({ code, context }))).toEqual([
      { code: "CONFIG_UNKNOWN_CHART_IN_ORDER", context: expect.objectContaining({ chartId: "gone" }) },
      { code: "CONFIG_ENABLED_NOT_IN_ORDER", context: { missingFromOrder: ["treemap"] } },
    ]);
  });

  it.each([
    [{ clusters: undefined }, "RESULT_CLUSTERS_NOT_ARRAY"],
    [{ clusters: [{ id: "c" }] }, "CLUSTER_MISSING_LEVEL"],
    [{ arguments: undefined }, "RESULT_ARGUMENTS_NOT_ARRAY"],
  ])("壊れた結果 %j を誤りにする", (broken, code) => {
    const result = validateResultData({ clusters: [{ id: "c", level: 1 }], arguments: [], ...broken } as never);
    expect(result.valid).toBe(false);
    expect(codes(result.errors)).toEqual([code]);
  });

  it("誤りの内容を、例外と、注意だけのときの整形にも残す", () => {
    const error = { code: "ERR1", message: "壊れています", severity: "error" as const };
    const warning = { code: "WARN1", message: "気になります", severity: "warning" as const };
    expect(() => assertValidation({ valid: false, errors: [error], warnings: [] }, "Test")).toThrow(
      "[ERR1] 壊れています",
    );
    const onlyWarning = formatValidationResult({ valid: true, errors: [], warnings: [warning] });
    expect(onlyWarning).toContain("[WARN1] 気になります");
    expect(onlyWarning).not.toContain("error(s)");
    expect(formatValidationResult({ valid: false, errors: [error], warnings: [] })).not.toContain("warning(s)");
  });

  it("注意があるときだけ、対象と内容をコンソールに出す", () => {
    const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    try {
      logValidationWarnings({ valid: true, errors: [], warnings: [] }, "対象");
      expect(warn).not.toHaveBeenCalled();
      logValidationWarnings(
        { valid: true, errors: [], warnings: [{ code: "WARN1", message: "気になります", severity: "warning" }] },
        "対象",
      );
      expect(warn).toHaveBeenCalledTimes(1);
      expect(warn.mock.calls[0][0]).toMatch(/対象[\s\S]*\[WARN1\] 気になります/);
    } finally {
      warn.mockRestore();
    }
  });
});
