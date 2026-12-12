export const LABEL_OBJECTIVES = [
  "future_return",
  "direction",
  "long_tp_sl_outcome",
  "short_tp_sl_outcome"
] as const;

export const LABEL_OUTPUT_FORMATS = [
  "regression",
  "binary_classification",
  "three_class_classification",
  "multi_class_classification"
] as const;

export const DIRECTION_MODES = [
  "three_class",
  "binary_long",
  "binary_short",
  "binary_long_short"
] as const;

export type LabelObjective = (typeof LABEL_OBJECTIVES)[number];
export type LabelOutputFormat = (typeof LABEL_OUTPUT_FORMATS)[number];
export type DirectionMode = (typeof DIRECTION_MODES)[number];

const SOURCE_GROUP_MAP: Record<string, "aggtrade" | "markprice"> = {
  "ohlcv.open": "aggtrade",
  "ohlcv.high": "aggtrade",
  "ohlcv.low": "aggtrade",
  "ohlcv.close": "aggtrade",
  "aggtrade.open": "aggtrade",
  "aggtrade.high": "aggtrade",
  "aggtrade.low": "aggtrade",
  "aggtrade.close": "aggtrade",
  "aggtrade.vwap": "aggtrade",
  "mark.mark_price": "markprice",
  "mark.index_price": "markprice",
  price_open: "aggtrade",
  price_high: "aggtrade",
  price_low: "aggtrade",
  price_close: "aggtrade",
  vwap: "aggtrade",
  mark_price: "markprice",
  index_price: "markprice"
};

function normalizeText(value: string): string {
  return value.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

export function isLabelObjective(value: string): value is LabelObjective {
  const normalized = normalizeText(value);
  return LABEL_OBJECTIVES.includes(normalized as LabelObjective);
}

export function isLabelOutputFormat(value: string): value is LabelOutputFormat {
  const normalized = normalizeText(value);
  return LABEL_OUTPUT_FORMATS.includes(normalized as LabelOutputFormat);
}

export function isDirectionMode(value: string): value is DirectionMode {
  const normalized = normalizeText(value);
  return DIRECTION_MODES.includes(normalized as DirectionMode);
}

export function getAllowedOutputFormats(objective: LabelObjective, directionMode: DirectionMode): LabelOutputFormat[] {
  if (objective === "future_return") {
    return ["regression"];
  }
  if (objective === "direction") {
    if (directionMode === "three_class") {
      return ["three_class_classification"];
    }
    return ["binary_classification"];
  }
  return ["binary_classification", "three_class_classification", "multi_class_classification"];
}

export function getDefaultOutputFormat(objective: LabelObjective, directionMode: DirectionMode): LabelOutputFormat {
  return getAllowedOutputFormats(objective, directionMode)[0];
}

export function isClassificationOutput(format: LabelOutputFormat): boolean {
  return format !== "regression";
}

export function expectedModelObjectiveForLabel(format: LabelOutputFormat): "regression" | "binary_classification" | "multiclass_classification" {
  if (format === "regression") {
    return "regression";
  }
  if (format === "binary_classification") {
    return "binary_classification";
  }
  return "multiclass_classification";
}

export function isModelObjectiveCompatible(modelObjective: string, labelOutput: LabelOutputFormat): boolean {
  return normalizeText(modelObjective) === expectedModelObjectiveForLabel(labelOutput);
}

export function getSourceGroup(source: string): "aggtrade" | "markprice" | null {
  const normalized = normalizeText(source);
  return SOURCE_GROUP_MAP[normalized] || null;
}

export function getObjectiveLabel(objective: LabelObjective): string {
  if (objective === "future_return") {
    return "Future Return";
  }
  if (objective === "direction") {
    return "Direction";
  }
  if (objective === "long_tp_sl_outcome") {
    return "Long TP/SL Outcome";
  }
  return "Short TP/SL Outcome";
}

export function getOutputLabel(format: LabelOutputFormat): string {
  if (format === "regression") {
    return "Regression";
  }
  if (format === "binary_classification") {
    return "Binary Classification";
  }
  if (format === "three_class_classification") {
    return "Three-Class Classification";
  }
  return "Multi-Class Classification";
}

export function getClassMappingPreview(
  objective: LabelObjective,
  directionMode: DirectionMode,
  outputFormat: LabelOutputFormat
): Array<{ key: string; value: string }> {
  if (objective === "direction") {
    if (directionMode === "three_class") {
      return [{ key: "-1", value: "short" }, { key: "0", value: "neutral" }, { key: "1", value: "long" }];
    }
    if (directionMode === "binary_short") {
      return [{ key: "0", value: "not_short" }, { key: "1", value: "short" }];
    }
    if (directionMode === "binary_long_short") {
      return [{ key: "0", value: "short" }, { key: "1", value: "long" }];
    }
    return [{ key: "0", value: "not_long" }, { key: "1", value: "long" }];
  }

  if (objective === "future_return") {
    return [];
  }

  if (outputFormat === "binary_classification") {
    return [{ key: "0", value: "sl_first_loss" }, { key: "1", value: "tp_first_win" }];
  }
  if (outputFormat === "three_class_classification") {
    return [{ key: "-1", value: "sl_first_loss" }, { key: "0", value: "no_touch" }, { key: "1", value: "tp_first_win" }];
  }
  return [
    { key: "0", value: "sl_first_loss" },
    { key: "1", value: "timeout" },
    { key: "2", value: "tp_first_win" },
    { key: "3", value: "ambiguous" }
  ];
}
