import { z } from "zod";

const unknownRecordSchema = z.record(z.string(), z.unknown());

export const runCreateRequestSchema = z.object({
  run_name: z.string().max(160).optional(),
  notes: z.string().max(5000).optional(),
  dataset_id: z.string(),
  feature_set_id: z.string(),
  label_set_id: z.string(),
  model_id: z.string(),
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
  optimizer: z.object({
    enabled: z.boolean(),
    max_runs: z.number().int().min(1).optional(),
    seed: z.number().int().optional()
  }).superRefine((value, context) => {
    if (value.enabled && value.max_runs === undefined) {
      context.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["max_runs"],
        message: "max_runs required when optimizer enabled"
      });
    }
  }).optional(),
  shap: z.object({
    enabled: z.boolean()
  }).optional(),
  notify_on_completion: z.boolean().optional()
});

export const ruleBasedRunCreateRequestSchema = z.object({
  run_name: z.string().max(160).optional(),
  notes: z.string().max(5000).optional(),
  strategy_id: z.string(),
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

export const runCreateResponseSchema = z.object({
  run_id: z.string(),
  status: z.string()
});

export const runEstimateProfileRequestSchema = z.object({
  dataset_id: z.string(),
  feature_set_id: z.string(),
  label_set_id: z.string(),
  model_id: z.string(),
  optimizer: z.object({
    enabled: z.boolean(),
    max_runs: z.number().int().min(1).optional(),
    seed: z.number().int().optional()
  }).superRefine((value, context) => {
    if (value.enabled && value.max_runs === undefined) {
      context.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["max_runs"],
        message: "max_runs required when optimizer enabled"
      });
    }
  }).optional(),
  shap: z.object({
    enabled: z.boolean()
  }).optional()
});

export const runEstimateProfileResponseSchema = z.object({
  complexity_tier: z.enum(["low", "medium", "high"]),
  complexity_score: z.number().int().min(0).max(100),
  estimated_runtime_min_minutes: z.number().int().min(1),
  estimated_runtime_max_minutes: z.number().int().min(1),
  inputs_snapshot: unknownRecordSchema.default({})
});

export const runLaunchPreviewSchema = z.object({
  mode: z.enum(["advanced", "rule_based", "basic", "basic_rule_based"]),
  run_type: z.enum(["model", "rule_based"]),
  summary: unknownRecordSchema.default({}),
  dataset: unknownRecordSchema.default({}),
  feature_set: unknownRecordSchema.default({}),
  label_set: unknownRecordSchema.nullable().optional(),
  model: unknownRecordSchema.nullable().optional(),
  strategy: unknownRecordSchema.nullable().optional(),
  execution: unknownRecordSchema.default({}),
  config: z.object({
    snapshot_config: unknownRecordSchema.default({}),
    compiled_config: unknownRecordSchema.default({}),
    config_hash: z.string().nullable().optional()
  }),
  validation: z.object({
    valid: z.boolean(),
    checks: z.array(z.object({
      key: z.string(),
      label: z.string(),
      status: z.enum(["passed", "failed"]),
      message: z.string().nullable().optional()
    })).default([])
  }),
  estimate_profile: runEstimateProfileResponseSchema.nullable().optional()
});

export const runSummarySchema = z.object({
  run_id: z.string(),
  run_name: z.string(),
  notes: z.string().nullable().optional(),
  run_type: z.enum(["model", "rule_based"]),
  dataset_id: z.string(),
  feature_set_id: z.string(),
  label_set_id: z.string().nullable().optional(),
  model_id: z.string().nullable().optional(),
  strategy_id: z.string().nullable().optional(),
  dataset_name: z.string().nullable().optional(),
  provider: z.string().nullable().optional(),
  market_type: z.string().nullable().optional(),
  train_start_date: z.string().nullable().optional(),
  train_end_date: z.string().nullable().optional(),
  backtest_start_date: z.string().nullable().optional(),
  backtest_end_date: z.string().nullable().optional(),
  feature_set_name: z.string().nullable().optional(),
  label_set_name: z.string().nullable().optional(),
  model_name: z.string().nullable().optional(),
  validation_strategy: z.string().nullable().optional(),
  strategy_name: z.string().nullable().optional(),
  notify_on_completion: z.boolean().optional(),
  status: z.string(),
  current_step: z.string().nullable().optional(),
  progress_pct: z.number().nullable().optional(),
  display_message: z.string().nullable().optional(),
  error_message: z.string().nullable().optional(),
  symbol: z.string(),
  timeframe: z.string(),
  requested_at: z.string(),
  started_at: z.string().nullable().optional(),
  finished_at: z.string().nullable().optional(),
  optimizer_enabled: z.boolean().nullable().optional(),
  shap_enabled: z.boolean().nullable().optional()
});

export const runSummaryListSchema = z.array(runSummarySchema);

export const runEventSchema = z.object({
  id: z.number(),
  event_id: z.string(),
  event_sequence: z.number(),
  run_id: z.string(),
  user_id: z.string(),
  status: z.string(),
  event_type: z.string(),
  step: z.string(),
  message: z.string(),
  progress_pct: z.number().nullable().optional(),
  error_code: z.string().nullable().optional(),
  error_message: z.string().nullable().optional(),
  created_at: z.string()
});

export const runArtifactSchema = z.object({
  artifact_key: z.string(),
  artifact_type: z.string(),
  size_bytes: z.number().nullable().optional(),
  filename: z.string(),
  created_at: z.string(),
  can_download: z.boolean().optional().default(true)
});

export const runDetailSchema = z.object({
  run: runSummarySchema,
  timeline: z.array(runEventSchema),
  results: unknownRecordSchema,
  artifacts: z.array(runArtifactSchema)
});

export const runEventsSessionResponseSchema = z.object({
  run_id: z.string(),
  expires_at: z.string()
});

export const artifactPreviewSchema = z.object({
  artifact_id: z.number(),
  artifact_key: z.string(),
  artifact_type: z.string(),
  filename: z.string(),
  columns: z.array(z.string()),
  row_count: z.number(),
  rows: z.array(unknownRecordSchema)
});

export const runTradeRowSchema = z.object({
  trade_id: z.string(),
  entry_ts: z.string(),
  exit_ts: z.string(),
  side: z.enum(["long", "short"]),
  entry_price: z.number(),
  exit_price: z.number(),
  gross_bps: z.number(),
  fee_bps: z.number(),
  net_bps: z.number(),
  hold_bars: z.number().int(),
  status: z.enum(["win", "loss", "flat"]),
  entry_reason_code: z.string().nullable().optional(),
  close_reason_code: z.string().nullable().optional(),
  spread_bps: z.number().nullable().optional(),
  slippage_bps: z.number().nullable().optional(),
  est_cost_bps: z.number().nullable().optional()
});

export const runTradesListSchema = z.object({
  rows: z.array(runTradeRowSchema),
  total: z.number().int(),
  limit: z.number().int(),
  offset: z.number().int(),
  showing_from: z.number().int(),
  showing_to: z.number().int()
});

export const runModelInsightsSchema = z.object({
  run_id: z.string(),
  shap: z.object({
    enabled: z.boolean(),
    available: z.boolean(),
    message: z.string(),
    ret_top_features: z.array(z.object({
      feature: z.string(),
      mean_abs_shap: z.number().nullable().optional(),
      max_abs_shap: z.number().nullable().optional(),
      signed_mean_shap: z.number().nullable().optional(),
      direction_corr: z.number().nullable().optional()
    })),
    unc_top_features: z.array(z.object({
      feature: z.string(),
      mean_abs_shap: z.number().nullable().optional(),
      max_abs_shap: z.number().nullable().optional(),
      signed_mean_shap: z.number().nullable().optional(),
      direction_corr: z.number().nullable().optional()
    })),
    reconstruction_ret: z.object({
      rows: z.number().int(),
      mae: z.number().nullable().optional(),
      p95_abs: z.number().nullable().optional(),
      max_abs: z.number().nullable().optional()
    }),
    reconstruction_unc: z.object({
      rows: z.number().int(),
      mae: z.number().nullable().optional(),
      p95_abs: z.number().nullable().optional(),
      max_abs: z.number().nullable().optional()
    }),
    distribution: z.record(z.string(), z.unknown()).default({})
  }),
  validation: z.object({
    strategy: z.string(),
    fold_count: z.number().int(),
    fold_metrics: z.array(z.record(z.string(), z.unknown())).default([]),
    coverage: z.record(z.string(), z.unknown()).default({})
  }),
  quality_flags: z.object({
    selection_passed: z.boolean().nullable().optional(),
    gate_passed: z.boolean().nullable().optional(),
    gate_fail_reasons: z.array(z.string()).default([])
  }),
  kpis: z.object({
    fold_count: z.number().int(),
    oof_coverage_pct: z.number().nullable().optional(),
    rows_used: z.number().nullable().optional(),
    shap_ret_rows: z.number().nullable().optional(),
    shap_unc_rows: z.number().nullable().optional(),
    shap_reconstruction_mae_ret: z.number().nullable().optional(),
    ic_mean: z.number().nullable().optional(),
    ic_std: z.number().nullable().optional(),
    icir: z.number().nullable().optional()
  })
});
