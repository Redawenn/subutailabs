import type { SavedLabelSet } from "@/shared/lib/schemas";
import {
  type DirectionMode,
  type LabelObjective,
  type LabelOutputFormat,
  getClassMappingPreview,
  getDefaultOutputFormat,
  isClassificationOutput,
  isDirectionMode,
  isLabelObjective,
  isLabelOutputFormat
} from "./label-compat";

export const LABEL_WIZARD_STEPS = [
  "Basic Info",
  "Label Objective",
  "Objective Settings",
  "Time & Entry",
  "Output Format",
  "Class Mapping",
  "Summary",
  "Save"
] as const;

export type LabelWizardFormValues = {
  name: string;
  description: string;
  objective: LabelObjective;
  outputFormat: LabelOutputFormat;
  horizonMinutes: string;
  returnType: "log_return" | "percent_return";
  directionMode: DirectionMode;
  upperThreshold: string;
  lowerThreshold: string;
  neutralPolicy: "keep" | "drop" | "map_to_negative";
  takeProfitValue: string;
  takeProfitType: "percent" | "bps";
  stopLossValue: string;
  stopLossType: "percent" | "bps";
  noTouchPolicy: "drop" | "map_to_loss" | "keep_as_neutral" | "keep_as_timeout";
  tieBreakPolicy: "conservative_sl_wins" | "optimistic_tp_wins" | "drop_ambiguous" | "keep_ambiguous";
};

export const DEFAULT_LABEL_FORM: LabelWizardFormValues = {
  name: "",
  description: "",
  objective: "future_return",
  outputFormat: "regression",
  horizonMinutes: "15",
  returnType: "log_return",
  directionMode: "three_class",
  upperThreshold: "0.002",
  lowerThreshold: "-0.002",
  neutralPolicy: "keep",
  takeProfitValue: "0.003",
  takeProfitType: "percent",
  stopLossValue: "0.002",
  stopLossType: "percent",
  noTouchPolicy: "drop",
  tieBreakPolicy: "conservative_sl_wins"
};

const TIMEFRAME_MINUTES = 5;
const DERIVED_TIMEFRAMES = [
  { key: "5m", minutes: 5 },
  { key: "10m", minutes: 10 },
  { key: "15m", minutes: 15 },
  { key: "30m", minutes: 30 },
  { key: "1h", minutes: 60 },
  { key: "4h", minutes: 240 },
  { key: "1d", minutes: 1440 }
] as const;

export function resolveHorizonBars(horizonMinutes: string): { bars: number | null; error: string } {
  const parsed = Number(horizonMinutes);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return { bars: null, error: "Horizon minutes must be a positive number." };
  }
  if (!Number.isInteger(parsed)) {
    return { bars: null, error: "Horizon minutes must be an integer." };
  }
  if (parsed % TIMEFRAME_MINUTES !== 0) {
    return { bars: null, error: `Horizon minutes must be divisible by ${TIMEFRAME_MINUTES}.` };
  }
  const bars = parsed / TIMEFRAME_MINUTES;
  if (bars <= 0) {
    return { bars: null, error: "Derived horizon bars must be positive." };
  }
  return { bars, error: "" };
}

export type DerivedHorizonRow = {
  timeframe: (typeof DERIVED_TIMEFRAMES)[number]["key"];
  bars: number | null;
  compatible: boolean;
};

export function buildDerivedHorizonRows(horizonMinutes: string): { rows: DerivedHorizonRow[]; error: string } {
  const parsed = Number(horizonMinutes);
  if (!Number.isFinite(parsed) || parsed <= 0 || !Number.isInteger(parsed)) {
    return {
      rows: DERIVED_TIMEFRAMES.map((item) => ({ timeframe: item.key, bars: null, compatible: false })),
      error: "Horizon minutes must be a positive integer."
    };
  }
  const rows = DERIVED_TIMEFRAMES.map((item) => {
    if (parsed % item.minutes !== 0) {
      return { timeframe: item.key, bars: null, compatible: false };
    }
    return { timeframe: item.key, bars: parsed / item.minutes, compatible: true };
  });
  return { rows, error: "" };
}

export function estimateRequiredSourceGroups(_form: LabelWizardFormValues): string[] {
  // The entry/exit price is fixed by the system to price_open (aggtrade); every label type requires aggtrade.
  return ["aggtrade"];
}

export function applyObjectiveDefaults(current: LabelWizardFormValues, nextObjective: LabelObjective): LabelWizardFormValues {
  if (nextObjective === "future_return") {
    return {
      ...current,
      objective: nextObjective,
      outputFormat: "regression",
      returnType: "log_return"
    };
  }
  if (nextObjective === "direction") {
    return {
      ...current,
      objective: nextObjective,
      directionMode: "three_class",
      outputFormat: "three_class_classification",
      returnType: "log_return",
      neutralPolicy: "keep"
    };
  }
  return {
    ...current,
    objective: nextObjective,
    outputFormat: "binary_classification",
    noTouchPolicy: "drop",
    tieBreakPolicy: "conservative_sl_wins"
  };
}

function asRecord(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return {};
  }
  return value as Record<string, unknown>;
}

function getString(record: Record<string, unknown>, key: string, fallback: string): string {
  const value = record[key];
  if (typeof value === "string" && value.trim()) {
    return value;
  }
  return fallback;
}

function getNumber(record: Record<string, unknown>, key: string, fallback: number): number {
  const value = record[key];
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  return fallback;
}

export function toLabelFormValues(saved: SavedLabelSet): LabelWizardFormValues {
  const spec = asRecord(saved.label_spec);
  const objectiveRaw = getString(spec, "objective", DEFAULT_LABEL_FORM.objective);
  const objective: LabelObjective = isLabelObjective(objectiveRaw) ? objectiveRaw : DEFAULT_LABEL_FORM.objective;
  const directionModeRaw = getString(spec, "direction_mode", DEFAULT_LABEL_FORM.directionMode);
  const directionMode: DirectionMode = isDirectionMode(directionModeRaw) ? directionModeRaw : DEFAULT_LABEL_FORM.directionMode;
  const outputRaw = getString(spec, "output_format", getDefaultOutputFormat(objective, directionMode));
  const outputFormat: LabelOutputFormat = isLabelOutputFormat(outputRaw) ? outputRaw : getDefaultOutputFormat(objective, directionMode);
  const horizonBars = getNumber(spec, "horizon_bars", 3);

  const takeProfit = asRecord(spec.take_profit);
  const stopLoss = asRecord(spec.stop_loss);

  return {
    ...DEFAULT_LABEL_FORM,
    name: saved.name,
    description: saved.description || "",
    objective,
    outputFormat,
    horizonMinutes: String(horizonBars * TIMEFRAME_MINUTES),
    returnType: getString(spec, "return_type", DEFAULT_LABEL_FORM.returnType) as LabelWizardFormValues["returnType"],
    directionMode,
    upperThreshold: String(getNumber(spec, "upper_threshold", Number(DEFAULT_LABEL_FORM.upperThreshold))),
    lowerThreshold: String(getNumber(spec, "lower_threshold", Number(DEFAULT_LABEL_FORM.lowerThreshold))),
    neutralPolicy: getString(spec, "neutral_policy", DEFAULT_LABEL_FORM.neutralPolicy) as LabelWizardFormValues["neutralPolicy"],
    takeProfitValue: String(getNumber(takeProfit, "value", Number(DEFAULT_LABEL_FORM.takeProfitValue))),
    takeProfitType: getString(takeProfit, "type", DEFAULT_LABEL_FORM.takeProfitType) as LabelWizardFormValues["takeProfitType"],
    stopLossValue: String(getNumber(stopLoss, "value", Number(DEFAULT_LABEL_FORM.stopLossValue))),
    stopLossType: getString(stopLoss, "type", DEFAULT_LABEL_FORM.stopLossType) as LabelWizardFormValues["stopLossType"],
    noTouchPolicy: getString(spec, "no_touch_policy", DEFAULT_LABEL_FORM.noTouchPolicy) as LabelWizardFormValues["noTouchPolicy"],
    tieBreakPolicy: getString(spec, "tie_break_policy", DEFAULT_LABEL_FORM.tieBreakPolicy) as LabelWizardFormValues["tieBreakPolicy"]
  };
}

export function getClassMappingRows(form: LabelWizardFormValues): Array<{ key: string; value: string }> {
  return getClassMappingPreview(form.objective, form.directionMode, form.outputFormat);
}

export function isClassMappingStepAutoSkipped(form: LabelWizardFormValues): boolean {
  return !isClassificationOutput(form.outputFormat);
}
