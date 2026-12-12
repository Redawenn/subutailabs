import { z } from "zod";

const unknownRecordSchema = z.record(z.string(), z.unknown());

export const equityCurvePointSchema = z.object({
  timestamp: z.string(),
  equity_pct: z.number(),
  benchmark_pct: z.number().nullable().optional(),
  drawdown_pct: z.number().nullable().optional()
});

// Wallet (balance) summary; embedded under backtest_summary.wallet (optional).
export const walletSummarySchema = z.object({
  initial_balance: z.number(),
  final_equity: z.number(),
  peak_equity: z.number().optional(),
  total_return_pct: z.number(),
  max_drawdown_pct: z.number().optional(),
  max_drawdown_quote: z.number().optional(),
  total_fees_quote: z.number().optional(),
  configured_leverage: z.number().optional(),
  avg_exposure_pct: z.number().optional(),
  max_exposure_pct: z.number().optional(),
  ruin: z.boolean().optional()
}).partial().passthrough();

export const runAnalyticsSchema = z.object({
  run_id: z.string(),
  metrics: unknownRecordSchema,
  backtest_summary: unknownRecordSchema,
  equity_curve: z.array(equityCurvePointSchema),
  campaign: z.object({
    is_campaign: z.boolean(),
    requested_runs: z.number().nullable().optional(),
    attempted_runs: z.number().nullable().optional(),
    successful_runs: z.number().nullable().optional(),
    failed_runs: z.number().nullable().optional(),
    gate_passed_count: z.number().nullable().optional(),
    gate_failed_count: z.number().nullable().optional(),
    selected_model: unknownRecordSchema.nullable().optional(),
    aggregate_metrics: unknownRecordSchema.optional().default({}),
    selected_trial_id: z.number().nullable().optional(),
    active_trial: z
      .object({
        trial_id: z.number().nullable().optional(),
        status: z.string().optional().default("unavailable"),
        gate_passed: z.boolean().nullable().optional(),
        has_model_outputs: z.boolean().optional().default(false),
        has_full_outputs: z.boolean().optional().default(false),
        is_selected_model_trial: z.boolean().optional().default(false),
        message: z.string().optional().default("")
      })
      .nullable()
      .optional(),
    pareto: z
      .array(
        z.object({
          trial_id: z.number().nullable().optional(),
          values: z.array(z.number()).optional().default([]),
          model_id: z.string().nullable().optional()
        })
      )
      .optional()
      .default([])
  }).nullable().optional()
});

export const campaignTrialRowSchema = z.object({
  run_index: z.number(),
  trial_id: z.number().nullable().optional(),
  status: z.string(),
  gate_passed: z.boolean().nullable().optional(),
  gate_fail_reasons: z.array(z.string()).optional().default([]),
  rank: z.number().nullable().optional(),
  rank_score: z.number().nullable().optional(),
  model_id: z.string().nullable().optional(),
  baseline_mean_net_bps_all: z.number().nullable().optional(),
  baseline_worst_fold_mean_net_bps_all: z.number().nullable().optional(),
  baseline_top1_mean_net_bps_all: z.number().nullable().optional(),
  baseline_p1_5_mean_net_bps_all: z.number().nullable().optional(),
  baseline_trade_count: z.number().nullable().optional(),
  baseline_trade_rate: z.number().nullable().optional(),
  baseline_hit_rate: z.number().nullable().optional(),
  baseline_mean_net_bps_trade: z.number().nullable().optional(),
  active_feature_count: z.number().nullable().optional(),
  active_feature_count_by_tf: unknownRecordSchema.optional().default({}),
  included_subgroups: z.array(z.string()).optional().default([]),
  excluded_subgroups: z.array(z.string()).optional().default([]),
  started_utc: z.string().nullable().optional(),
  finished_utc: z.string().nullable().optional(),
  duration_sec: z.number().nullable().optional(),
  error: z.string().nullable().optional(),
  failure_reason: z.string().nullable().optional()
});

export const campaignTrialsSchema = z.object({
  run_id: z.string(),
  is_campaign: z.boolean(),
  total: z.number(),
  limit: z.number(),
  offset: z.number(),
  status_filter: z.string(),
  gate_filter: z.string(),
  sort: z.string(),
  rows: z.array(campaignTrialRowSchema)
});

export const runPriceSeriesSchema = z.object({
  run_id: z.string(),
  points: z
    .array(
      z.object({
        timestamp_ms: z.number(),
        close: z.number()
      })
    )
    .default([]),
  trades: z
    .array(
      z.object({
        trade_id: z.string(),
        entry_ts_ms: z.number(),
        exit_ts_ms: z.number(),
        side: z.string(),
        entry_price: z.number(),
        exit_price: z.number(),
        net_bps: z.number(),
        status: z.string()
      })
    )
    .default([])
});

export type EquityCurvePoint = z.infer<typeof equityCurvePointSchema>;
export type RunAnalytics = z.infer<typeof runAnalyticsSchema>;
export type RunPriceSeries = z.infer<typeof runPriceSeriesSchema>;
export type CampaignTrialRow = z.infer<typeof campaignTrialRowSchema>;
export type CampaignTrials = z.infer<typeof campaignTrialsSchema>;
