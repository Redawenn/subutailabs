export type StrategyWorkflowLimits = {
  maxEntryRules: number;
  maxExitRules: number;
  maxConditionsPerRule: number;
  maxTotalConditions: number;
};

export const DEFAULT_STRATEGY_WORKFLOW_LIMITS: StrategyWorkflowLimits = {
  maxEntryRules: 4,
  maxExitRules: 4,
  maxConditionsPerRule: 4,
  maxTotalConditions: 16
};

export function asPositiveInt(value: unknown, fallback: number): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return fallback;
  const floored = Math.floor(parsed);
  return floored > 0 ? floored : fallback;
}

export function normalizeStrategyWorkflowLimits(raw: Partial<StrategyWorkflowLimits> | null | undefined): StrategyWorkflowLimits {
  return {
    maxEntryRules: asPositiveInt(raw?.maxEntryRules, DEFAULT_STRATEGY_WORKFLOW_LIMITS.maxEntryRules),
    maxExitRules: asPositiveInt(raw?.maxExitRules, DEFAULT_STRATEGY_WORKFLOW_LIMITS.maxExitRules),
    maxConditionsPerRule: asPositiveInt(raw?.maxConditionsPerRule, DEFAULT_STRATEGY_WORKFLOW_LIMITS.maxConditionsPerRule),
    maxTotalConditions: asPositiveInt(raw?.maxTotalConditions, DEFAULT_STRATEGY_WORKFLOW_LIMITS.maxTotalConditions)
  };
}

export function readStrategyWorkflowLimitsFromEntitlements(limits: Record<string, unknown> | null | undefined): StrategyWorkflowLimits {
  return normalizeStrategyWorkflowLimits({
    maxEntryRules: Number(limits?.max_strategy_entry_rules),
    maxExitRules: Number(limits?.max_strategy_exit_rules),
    maxConditionsPerRule: Number(limits?.max_strategy_conditions_per_rule),
    maxTotalConditions: Number(limits?.max_strategy_total_conditions)
  });
}

export function asLimitOrMax(value: number | undefined): number {
  return asPositiveInt(value, Number.MAX_SAFE_INTEGER);
}
