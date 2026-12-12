import { z } from "zod";
import { timeframeSchema } from "./timeframe";

const dateDDMMYYYY = /^\d{2}\.\d{2}\.\d{4}$/;

export const basicRunOptionItemSchema = z.object({
  key: z.string(),
  label: z.string(),
  description: z.string().nullable().optional()
});

export const basicPredictionTargetOptionSchema = basicRunOptionItemSchema.extend({
  horizon_bars: z.number().int().positive(),
  upper_threshold: z.number(),
  lower_threshold: z.number()
});

export const basicRuleBasedTemplateOptionSchema = basicRunOptionItemSchema.extend({
  direction: z.enum(["long_only", "short_only", "long_short"])
});

export const basicRunOptionsSchema = z.object({
  timeframe: timeframeSchema,
  timeframes: z.array(timeframeSchema).default([]),
  symbols: z.array(z.string()),
  strategy_templates: z.array(basicRunOptionItemSchema),
  rule_based_templates: z.array(basicRuleBasedTemplateOptionSchema),
  prediction_targets: z.array(basicPredictionTargetOptionSchema),
  model_presets: z.array(basicRunOptionItemSchema),
  default_costs: z.object({
    min_expected_net_return_pct: z.number().min(0),
    min_signal_strength: z.number().min(0),
    uncertainty_floor_pct: z.number().gt(0),
    commission_pct: z.number().min(0),
    spread_pct: z.number().min(0),
    slippage_pct: z.number().min(0),
    initial_balance: z.number().gt(0),
    equity_fraction: z.number().gt(0).max(1),
    leverage: z.number().min(1)
  }),
  default_notify_on_completion: z.boolean()
});

export const basicRunCreateRequestSchema = z.object({
  run_name: z.string().max(160).optional(),
  notes: z.string().max(5000).optional(),
  symbol: z.string().min(3).max(24),
  timeframe: timeframeSchema,
  train_start_date: z.string().regex(dateDDMMYYYY),
  train_end_date: z.string().regex(dateDDMMYYYY),
  backtest_start_date: z.string().regex(dateDDMMYYYY),
  backtest_end_date: z.string().regex(dateDDMMYYYY),
  strategy_template: z.enum(["balanced_starter", "trend_following", "mean_reversion", "volatility_breakout"]),
  prediction_target: z.enum(["price_direction", "strong_move"]),
  model_preset: z.enum(["fast", "balanced", "deeper"]),
  decision: z.object({
    min_expected_net_return_pct: z.number().min(0),
    min_signal_strength: z.number().min(0),
    uncertainty_floor_pct: z.number().gt(0),
    commission_pct: z.number().min(0),
    spread_pct: z.number().min(0),
    slippage_pct: z.number().min(0)
  }),
  paperbroker: z.object({
    initial_balance: z.number().gt(0),
    equity_fraction: z.number().gt(0).max(1),
    leverage: z.number().min(1)
  }),
  notify_on_completion: z.boolean().optional()
});

export const basicRuleBasedRunCreateRequestSchema = z.object({
  run_name: z.string().max(160).optional(),
  notes: z.string().max(5000).optional(),
  symbol: z.string().min(3).max(24),
  timeframe: timeframeSchema,
  train_start_date: z.string().regex(dateDDMMYYYY),
  train_end_date: z.string().regex(dateDDMMYYYY),
  backtest_start_date: z.string().regex(dateDDMMYYYY),
  backtest_end_date: z.string().regex(dateDDMMYYYY),
  rule_template: z.enum(["rb_mean_reversion_long", "rb_trend_long_short", "rb_vol_breakout_long"]),
  decision: z.object({
    min_expected_net_return_pct: z.number().min(0),
    min_signal_strength: z.number().min(0),
    uncertainty_floor_pct: z.number().gt(0),
    commission_pct: z.number().min(0),
    spread_pct: z.number().min(0),
    slippage_pct: z.number().min(0)
  }),
  paperbroker: z.object({
    initial_balance: z.number().gt(0),
    equity_fraction: z.number().gt(0).max(1),
    leverage: z.number().min(1)
  }),
  notify_on_completion: z.boolean().optional()
});

export type BasicRunOptions = z.infer<typeof basicRunOptionsSchema>;
