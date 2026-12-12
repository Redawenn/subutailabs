export type ConditionDraft = {
  left: string;
  operator: string;
  rightKind: "const" | "feature";
  rightValue: string;
  rightFeature: string;
};

export type EntryRuleDraft = {
  action: "LONG" | "SHORT";
  logic: "and" | "or";
  conditions: ConditionDraft[];
};

export type ExitRuleDraft = {
  logic: "and" | "or";
  conditions: ConditionDraft[];
};

export const STRATEGY_OPERATOR_OPTIONS = [
  "<",
  "<=",
  ">",
  ">=",
  "==",
  "!=",
  "crosses_above",
  "crosses_below"
] as const;

export function defaultCondition(): ConditionDraft {
  return {
    left: "",
    operator: "<",
    rightKind: "const",
    rightValue: "0",
    rightFeature: ""
  };
}

export function defaultEntryRule(action: "LONG" | "SHORT" = "LONG"): EntryRuleDraft {
  return {
    action,
    logic: "and",
    conditions: [defaultCondition()]
  };
}

export function defaultExitRule(): ExitRuleDraft {
  return {
    logic: "or",
    conditions: [defaultCondition()]
  };
}

export function parseRequiredNumber(raw: string, field: string): number {
  const value = Number(String(raw || "").trim());
  if (!Number.isFinite(value)) {
    throw new Error(`${field} must be numeric.`);
  }
  return value;
}

function mapCondition(condition: unknown): ConditionDraft {
  const cond = (condition || {}) as Record<string, unknown>;
  const right = (cond.right || {}) as Record<string, unknown>;
  const rightKind = String(right.kind || "const").trim().toLowerCase() === "feature" ? "feature" : "const";
  return {
    left: String(cond.left || ""),
    operator: String(cond.operator || "<"),
    rightKind,
    rightValue: rightKind === "const" ? String(right.value ?? "0") : "0",
    rightFeature: rightKind === "feature" ? String(right.feature || "") : ""
  };
}

export function mapEntryRulesFromSaved(value: unknown): EntryRuleDraft[] {
  const list = Array.isArray(value) ? value : [];
  return list.map((rule) => {
    const raw = rule as Record<string, unknown>;
    return {
      action: String(raw.action || "LONG").toUpperCase() === "SHORT" ? "SHORT" : "LONG",
      logic: String(raw.logic || "and").toLowerCase() === "or" ? "or" : "and",
      conditions: Array.isArray(raw.conditions) && raw.conditions.length > 0
        ? raw.conditions.map(mapCondition)
        : [defaultCondition()]
    } satisfies EntryRuleDraft;
  });
}

export function mapExitRulesFromSaved(value: unknown): ExitRuleDraft[] {
  const list = Array.isArray(value) ? value : [];
  return list.map((rule) => {
    const raw = rule as Record<string, unknown>;
    return {
      logic: String(raw.logic || "or").toLowerCase() === "and" ? "and" : "or",
      conditions: Array.isArray(raw.conditions) && raw.conditions.length > 0
        ? raw.conditions.map(mapCondition)
        : [defaultCondition()]
    } satisfies ExitRuleDraft;
  });
}

export function toEntryRulePayload(rule: EntryRuleDraft) {
  return {
    action: rule.action,
    logic: rule.logic,
    conditions: rule.conditions.map((item) => ({
      left: item.left.trim(),
      operator: item.operator,
      right: item.rightKind === "feature"
        ? { kind: "feature", feature: item.rightFeature.trim() }
        : { kind: "const", value: parseRequiredNumber(item.rightValue, "Condition right value") }
    }))
  };
}

export function toExitRulePayload(rule: ExitRuleDraft) {
  return {
    logic: rule.logic,
    conditions: rule.conditions.map((item) => ({
      left: item.left.trim(),
      operator: item.operator,
      right: item.rightKind === "feature"
        ? { kind: "feature", feature: item.rightFeature.trim() }
        : { kind: "const", value: parseRequiredNumber(item.rightValue, "Condition right value") }
    }))
  };
}

export function deriveDirectionFromEntryRules(entryRules: EntryRuleDraft[]): "long_only" | "short_only" | "long_short" {
  const hasLong = entryRules.some((rule) => rule.action === "LONG");
  const hasShort = entryRules.some((rule) => rule.action === "SHORT");
  if (hasLong && hasShort) return "long_short";
  if (hasLong) return "long_only";
  if (hasShort) return "short_only";
  return "long_short";
}
