import { getAllowedOutputFormats, getDefaultOutputFormat } from "./label-compat";
import {
  type LabelWizardFormValues,
  resolveHorizonBars
} from "./label-form-state";

export {
  DEFAULT_LABEL_FORM,
  LABEL_WIZARD_STEPS,
  applyObjectiveDefaults,
  buildDerivedHorizonRows,
  estimateRequiredSourceGroups,
  getClassMappingRows,
  isClassMappingStepAutoSkipped,
  resolveHorizonBars,
  toLabelFormValues,
  type DerivedHorizonRow,
  type LabelWizardFormValues
} from "./label-form-state";

export type LabelValidationResult = {
  errors: string[];
  warnings: string[];
  fieldErrors: Record<string, string>;
};

type NumberFieldResult = { ok: true; value: number } | { ok: false; reason: string };

function parsePositiveFloat(value: string, fieldLabel: string): NumberFieldResult {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return { ok: false, reason: `${fieldLabel} must be a positive number.` };
  }
  return { ok: true, value: parsed };
}

function parseSignedFloat(value: string, fieldLabel: string): NumberFieldResult {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) {
    return { ok: false, reason: `${fieldLabel} must be numeric.` };
  }
  return { ok: true, value: parsed };
}

function normalizeTpSlPolicies(form: LabelWizardFormValues): LabelWizardFormValues {
  if (form.objective === "future_return") {
    return { ...form, outputFormat: "regression" };
  }
  if (form.objective === "direction") {
    const forcedOutput = getDefaultOutputFormat("direction", form.directionMode);
    const forcedNeutral = form.directionMode === "three_class" ? "keep" : form.directionMode === "binary_long_short" ? "drop" : form.neutralPolicy;
    return { ...form, outputFormat: forcedOutput, neutralPolicy: forcedNeutral };
  }
  return { ...form };
}

export function buildLabelSpecFromForm(formInput: LabelWizardFormValues): Record<string, unknown> {
  const form = normalizeTpSlPolicies(formInput);
  const horizon = resolveHorizonBars(form.horizonMinutes);
  if (!horizon.bars) {
    throw new Error(horizon.error);
  }

  // Entry/exit time and price (price_source, compare, entry) are fixed by the backend as a system
  // invariant (open[t+1] -> open[entry+horizon]); they are not sent from here.
  if (form.objective === "future_return") {
    return {
      objective: "future_return",
      output_format: "regression",
      return_type: form.returnType,
      horizon_bars: horizon.bars
    };
  }

  if (form.objective === "direction") {
    return {
      objective: "direction",
      output_format: getDefaultOutputFormat("direction", form.directionMode),
      return_type: form.returnType,
      horizon_bars: horizon.bars,
      direction_mode: form.directionMode,
      upper_threshold: Number(form.upperThreshold),
      lower_threshold: Number(form.lowerThreshold),
      neutral_policy: form.directionMode === "three_class" ? "keep" : form.neutralPolicy
    };
  }

  return {
    objective: form.objective,
    output_format: form.outputFormat,
    horizon_bars: horizon.bars,
    take_profit: { type: form.takeProfitType, value: Number(form.takeProfitValue) },
    stop_loss: { type: form.stopLossType, value: Number(form.stopLossValue) },
    no_touch_policy: form.noTouchPolicy,
    tie_break_policy: form.tieBreakPolicy
  };
}

export function validateLabelForm(formInput: LabelWizardFormValues): LabelValidationResult {
  const form = normalizeTpSlPolicies(formInput);
  const fieldErrors: Record<string, string> = {};
  const errors: string[] = [];
  const warnings: string[] = [];

  if (!form.name.trim()) {
    fieldErrors.name = "Name is required.";
  }

  const horizon = resolveHorizonBars(form.horizonMinutes);
  if (!horizon.bars) {
    fieldErrors.horizonMinutes = horizon.error;
  } else {
    if (horizon.bars === 1) {
      warnings.push("Horizon is 1 bar; this may be noisy.");
    }
    if (horizon.bars >= 24) {
      warnings.push("Horizon is long.");
    }
  }

  const allowedOutputs = getAllowedOutputFormats(form.objective, form.directionMode);
  if (!allowedOutputs.includes(form.outputFormat)) {
    fieldErrors.outputFormat = "Selected output format is incompatible with objective settings.";
  }

  if (form.objective === "future_return" && form.outputFormat !== "regression") {
    fieldErrors.outputFormat = "Future Return supports only regression output.";
  }

  if (form.objective === "direction") {
    const upper = parseSignedFloat(form.upperThreshold, "Upper threshold");
    const lower = parseSignedFloat(form.lowerThreshold, "Lower threshold");
    if (!upper.ok) {
      fieldErrors.upperThreshold = upper.reason;
    } else if (upper.value <= 0) {
      fieldErrors.upperThreshold = "Upper threshold must be greater than 0.";
    }
    if (!lower.ok) {
      fieldErrors.lowerThreshold = lower.reason;
    } else if (lower.value >= 0) {
      fieldErrors.lowerThreshold = "Lower threshold must be less than 0.";
    }
    if (form.directionMode === "three_class" && form.neutralPolicy !== "keep") {
      fieldErrors.neutralPolicy = "Three-class direction requires neutral_policy=keep.";
    }
    if (form.directionMode === "binary_long_short" && form.neutralPolicy !== "drop") {
      fieldErrors.neutralPolicy = "binary_long_short requires neutral_policy=drop.";
    }
  }

  if (form.objective === "long_tp_sl_outcome" || form.objective === "short_tp_sl_outcome") {
    const tp = parsePositiveFloat(form.takeProfitValue, "Take profit value");
    const sl = parsePositiveFloat(form.stopLossValue, "Stop loss value");
    if (!tp.ok) {
      fieldErrors.takeProfitValue = tp.reason;
    }
    if (!sl.ok) {
      fieldErrors.stopLossValue = sl.reason;
    }
    if (form.outputFormat === "binary_classification") {
      if (!["drop", "map_to_loss"].includes(form.noTouchPolicy)) {
        fieldErrors.noTouchPolicy = "Binary TP/SL requires no_touch_policy=drop or map_to_loss.";
      }
      if (form.tieBreakPolicy === "keep_ambiguous") {
        fieldErrors.tieBreakPolicy = "keep_ambiguous requires multi-class output.";
      }
    }
    if (form.outputFormat === "three_class_classification") {
      if (form.noTouchPolicy !== "keep_as_neutral") {
        fieldErrors.noTouchPolicy = "Three-class TP/SL requires no_touch_policy=keep_as_neutral.";
      }
      if (form.tieBreakPolicy === "keep_ambiguous") {
        fieldErrors.tieBreakPolicy = "keep_ambiguous requires multi-class output.";
      }
    }
    if (form.outputFormat === "multi_class_classification" && form.noTouchPolicy !== "keep_as_timeout") {
      fieldErrors.noTouchPolicy = "Multi-class TP/SL requires no_touch_policy=keep_as_timeout.";
    }
  }

  for (const message of Object.values(fieldErrors)) {
    errors.push(message);
  }

  return { errors, warnings, fieldErrors };
}

export function getStepErrors(form: LabelWizardFormValues, stepIndex: number): string[] {
  const result = validateLabelForm(form);
  const keysByStep: Record<number, string[]> = {
    0: ["name"],
    2: ["upperThreshold", "lowerThreshold", "neutralPolicy", "takeProfitValue", "stopLossValue", "noTouchPolicy", "tieBreakPolicy"],
    3: ["horizonMinutes"],
    4: ["outputFormat"]
  };
  const keys = keysByStep[stepIndex] || [];
  return keys.map((key) => result.fieldErrors[key]).filter((value): value is string => Boolean(value));
}
