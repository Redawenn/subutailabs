import { z } from "zod";
export {
  basicPredictionTargetOptionSchema,
  basicRuleBasedRunCreateRequestSchema,
  basicRuleBasedTemplateOptionSchema,
  basicRunCreateRequestSchema,
  basicRunOptionItemSchema,
  basicRunOptionsSchema
} from "./schemas-basic";
export type { BasicRunOptions } from "./schemas-basic";
import {
  adminAuditLogListSchema,
  adminAuditLogOutcomeSchema,
  adminAuditLogSchema,
  adminMeSchema,
  adminPlanAssignRequestSchema,
  adminPlanAssignResponseSchema
} from "./schemas-admin";
export {
  adminAuditLogListSchema,
  adminAuditLogOutcomeSchema,
  adminAuditLogSchema,
  adminMeSchema,
  adminPlanAssignRequestSchema,
  adminPlanAssignResponseSchema
} from "./schemas-admin";
import { campaignTrialRowSchema, campaignTrialsSchema, equityCurvePointSchema, runAnalyticsSchema, runPriceSeriesSchema } from "./schemas-run-analytics";
export { campaignTrialRowSchema, campaignTrialsSchema, equityCurvePointSchema, runAnalyticsSchema, runPriceSeriesSchema } from "./schemas-run-analytics";
import { artifactPreviewSchema, runCreateResponseSchema, runDetailSchema, runSummarySchema, runEventSchema, runArtifactSchema, runTradeRowSchema, runTradesListSchema, runModelInsightsSchema, runLaunchPreviewSchema } from "./schemas-runs-core";
import { runEstimateProfileRequestSchema, runEstimateProfileResponseSchema } from "./schemas-runs-core";
export { artifactPreviewSchema, ruleBasedRunCreateRequestSchema, runCreateRequestSchema, runCreateResponseSchema, runDetailSchema, runEventsSessionResponseSchema, runSummaryListSchema, runSummarySchema, runEventSchema, runArtifactSchema, runEstimateProfileRequestSchema, runEstimateProfileResponseSchema, runLaunchPreviewSchema, runTradeRowSchema, runTradesListSchema, runModelInsightsSchema } from "./schemas-runs-core";
import { savedStrategySchema, strategyPreviewResponseSchema } from "./schemas-strategy";
export { savedStrategyCreateSchema, savedStrategyListSchema, savedStrategyPatchSchema, savedStrategySchema, strategyPreviewRequestSchema, strategyPreviewResponseSchema } from "./schemas-strategy";
import { timeframeSchema } from "./timeframe";
export { timeframeSchema } from "./timeframe";
export type { Timeframe } from "./timeframe";
const dateDDMMYYYY = /^\d{2}\.\d{2}\.\d{4}$/;
const unknownRecordSchema = z.record(z.string(), z.unknown());
const datasetDataSourceSchema = z.enum(["ohlcv", "aggtrade", "metrics", "markprice"]);
export const savedDatasetSchema = z.object({
  id: z.string(),
  name: z.string(),
  provider: z.string(),
  market_type: z.string(),
  symbol: z.string(),
  timeframe: timeframeSchema,
  train_start_date: z.string().regex(dateDDMMYYYY),
  train_end_date: z.string().regex(dateDDMMYYYY),
  backtest_start_date: z.string().regex(dateDDMMYYYY),
  backtest_end_date: z.string().regex(dateDDMMYYYY),
  data_sources: z.array(datasetDataSourceSchema),
  source_groups: z.array(z.string()),
  estimated_train_rows: z.number(),
  estimated_backtest_rows: z.number(),
  status: z.enum(["ready"]),
  created_at: z.string(),
  updated_at: z.string()
});
export const savedDatasetCreateSchema = z.object({
  name: z.string().min(1).max(128),
  provider: z.string().min(1).max(64),
  market_type: z.string().min(1).max(64),
  symbol: z.string().min(3).max(24),
  timeframe: timeframeSchema,
  train_start_date: z.string().regex(dateDDMMYYYY),
  train_end_date: z.string().regex(dateDDMMYYYY),
  backtest_start_date: z.string().regex(dateDDMMYYYY),
  backtest_end_date: z.string().regex(dateDDMMYYYY)
});
export const savedDatasetPatchSchema = savedDatasetCreateSchema.partial();
export const savedDatasetListSchema = z.array(savedDatasetSchema);
export const savedFeatureSetSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional(),
  feature_mode: z.enum(["create", "select"]),
  feature_plan_ui_spec: unknownRecordSchema,
  canonical_plan_hash: z.string(),
  max_lookback_bars: z.number(),
  schema_version: z.number(),
  op_catalog_version: z.number(),
  feature_columns: z.array(z.string()),
  required_source_groups: z.array(z.string()),
  status: z.enum(["ready"]),
  created_at: z.string(),
  updated_at: z.string()
});
export const savedFeatureSetCreateSchema = z.object({
  name: z.string().min(1).max(128),
  description: z.string().max(1000).optional().nullable(),
  feature_mode: z.enum(["create", "select"]),
  feature_plan_ui_spec: unknownRecordSchema
});
export const savedFeatureSetPatchSchema = savedFeatureSetCreateSchema.partial();
export const savedFeatureSetListSchema = z.array(savedFeatureSetSchema);
export const savedLabelSetSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional(),
  label_spec: unknownRecordSchema,
  canonical_label_spec: unknownRecordSchema,
  label_spec_hash: z.string(),
  objective: z.string(),
  output_format: z.string(),
  target_column: z.string(),
  class_mapping: z.record(z.string(), z.string()),
  required_source_groups: z.array(z.string()),
  status: z.enum(["ready"]),
  created_at: z.string(),
  updated_at: z.string()
});
export const savedLabelSetCreateSchema = z.object({
  name: z.string().min(1).max(128),
  description: z.string().max(1000).optional().nullable(),
  label_spec: unknownRecordSchema
});
export const savedLabelSetPatchSchema = savedLabelSetCreateSchema.partial();
export const savedLabelSetListSchema = z.array(savedLabelSetSchema);
export const savedModelSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional(),
  model_type: z.string(),
  objective: z.string(),
  validation_strategy: z.string(),
  preset_key: z.string().nullable().optional(),
  modeltrainer: unknownRecordSchema,
  status: z.enum(["ready"]),
  created_at: z.string(),
  updated_at: z.string()
});
export const savedModelCreateSchema = z.object({
  name: z.string().min(1).max(128),
  description: z.string().max(1000).optional().nullable(),
  model_type: z.string().min(1).max(64),
  objective: z.string().min(1).max(64),
  validation_strategy: z.string().min(1).max(64),
  preset_key: z.string().min(1).max(32).optional().nullable(),
  modeltrainer: unknownRecordSchema
});
export const savedModelPatchSchema = savedModelCreateSchema.partial();
export const savedModelListSchema = z.array(savedModelSchema);
export const runCompilePreviewRequestSchema = z.object({
  feature_mode: z.enum(["create", "select"]),
  feature_plan_ui_spec: unknownRecordSchema
});
export const runCompilePreviewResponseSchema = z.object({
  feature_mode: z.enum(["create", "select"]),
  schema_version: z.number(),
  op_catalog_version: z.number(),
  canonical_plan_hash: z.string(),
  max_lookback_bars: z.number(),
  feature_columns: z.array(z.string()),
  cards: z.array(unknownRecordSchema)
});
export const featureSetPreviewRequestSchema = z.object({
  dataset_id: z.string(),
  feature_mode: z.enum(["create", "select"]),
  feature_plan_ui_spec: unknownRecordSchema,
  limit: z.number().int().min(1).max(2000)
});
export const featureSetPreviewResponseSchema = z.object({
  feature_mode: z.enum(["create", "select"]),
  timeframe: timeframeSchema,
  schema_version: z.number(),
  op_catalog_version: z.number(),
  canonical_plan_hash: z.string(),
  max_lookback_bars: z.number(),
  feature_columns: z.array(z.string()),
  required_source_groups: z.array(z.string()),
  validation: z.object({
    status: z.enum(["valid", "invalid"]),
    checks: z.array(z.object({
      key: z.string(),
      label: z.string(),
      status: z.enum(["passed", "failed"]),
      message: z.string().nullable().optional()
    }))
  }),
  preview: z.object({
    columns: z.array(z.string()),
    row_count: z.number(),
    rows: z.array(unknownRecordSchema)
  })
});
export const indicatorCatalogParamSchema = z.object({
  name: z.string(),
  type: z.string(),
  default: z.unknown().optional(),
  min: z.number().optional().nullable(),
  max: z.number().optional().nullable(),
  options: z.array(z.string()).optional().nullable()
});
export const indicatorCatalogItemSchema = z.object({
  key: z.string(),
  label: z.string(),
  category: z.string(),
  formula: z.string(),
  source_groups: z.array(z.string()),
  required_fields: z.array(z.string()),
  params: z.array(indicatorCatalogParamSchema),
  outputs: z.array(z.string()).optional().default([]),
  default_output: z.string().nullable().optional()
});
export const indicatorCatalogListSchema = z.array(indicatorCatalogItemSchema);
export const notificationSchema = z.object({
  id: z.number(),
  run_id: z.string().nullable().optional(),
  type: z.string(),
  title: z.string(),
  message: z.string(),
  read_at: z.string().nullable().optional(),
  created_at: z.string()
});
export const notificationListSchema = z.array(notificationSchema);
export const searchResultSchema = z.object({
  type: z.enum(["run", "dataset", "feature_set", "model", "strategy"]),
  id: z.string(),
  label: z.string(),
  description: z.string(),
  href: z.string()
});
export const searchResultListSchema = z.array(searchResultSchema);
export const overviewSchema = z.object({
  stats: z.object({
    active_runs: z.number(),
    total_runs: z.number(),
    queued_runs: z.number(),
    completed_runs: z.number(),
    failed_runs: z.number(),
    success_rate_pct: z.number(),
    datasets_ready: z.number(),
    labels_ready: z.number(),
    models_ready: z.number(),
    strategies_ready: z.number()
  }),
  current_run: runSummarySchema.nullable().optional(),
  recent_runs: z.array(runSummarySchema),
  notifications: z.array(notificationSchema),
  equity_curve: z.array(equityCurvePointSchema)
});
export const entitlementMeSchema = z.object({
  user_id: z.string(),
  plan_key: z.string(),
  plan_name: z.string(),
  limits: unknownRecordSchema,
  capabilities: unknownRecordSchema,
  monthly_usage: z.record(z.string(), z.number()),
  remaining: z.record(z.string(), z.number()),
  current_period_utc: z.string()
});
export const publicPlanSchema = z.object({
  plan_key: z.string(),
  display_name: z.string(),
  description: z.string(),
  sort_order: z.number(),
  highlights: z.array(z.string())
});
export const publicPlanListSchema = z.array(publicPlanSchema);
export type SavedDataset = z.infer<typeof savedDatasetSchema>;
export type SavedFeatureSet = z.infer<typeof savedFeatureSetSchema>;
export type FeatureSetPreviewResponse = z.infer<typeof featureSetPreviewResponseSchema>;
export type IndicatorCatalogItem = z.infer<typeof indicatorCatalogItemSchema>;
export type SavedLabelSet = z.infer<typeof savedLabelSetSchema>;
export type SavedModel = z.infer<typeof savedModelSchema>;
export type SavedStrategy = z.infer<typeof savedStrategySchema>;
export type StrategyPreviewResponse = z.infer<typeof strategyPreviewResponseSchema>;
export type RunSummary = z.infer<typeof runSummarySchema>;
export type RunEvent = z.infer<typeof runEventSchema>;
export type RunArtifact = z.infer<typeof runArtifactSchema>;
export type RunDetail = z.infer<typeof runDetailSchema>;
export type ArtifactPreview = z.infer<typeof artifactPreviewSchema>;
export type RunTradeRow = z.infer<typeof runTradeRowSchema>;
export type RunTradesList = z.infer<typeof runTradesListSchema>;
export type RunModelInsights = z.infer<typeof runModelInsightsSchema>;
export type RunCreateResponse = z.infer<typeof runCreateResponseSchema>;
export type RunEstimateProfile = z.infer<typeof runEstimateProfileResponseSchema>;
export type RunLaunchPreview = z.infer<typeof runLaunchPreviewSchema>;
export type EquityCurvePoint = z.infer<typeof equityCurvePointSchema>;
export type RunAnalytics = z.infer<typeof runAnalyticsSchema>;
export type RunPriceSeries = z.infer<typeof runPriceSeriesSchema>;
export type Notification = z.infer<typeof notificationSchema>;
export type CampaignTrialRow = z.infer<typeof campaignTrialRowSchema>;
export type CampaignTrials = z.infer<typeof campaignTrialsSchema>;
export type SearchResult = z.infer<typeof searchResultSchema>;
export type Overview = z.infer<typeof overviewSchema>;
export type EntitlementMe = z.infer<typeof entitlementMeSchema>;
export type PublicPlan = z.infer<typeof publicPlanSchema>;
export type AdminMe = z.infer<typeof adminMeSchema>;
export type AdminPlanAssignRequest = z.infer<typeof adminPlanAssignRequestSchema>;
export type AdminPlanAssignResponse = z.infer<typeof adminPlanAssignResponseSchema>;
export type AdminAuditLog = z.infer<typeof adminAuditLogSchema>;
export type AdminAuditLogList = z.infer<typeof adminAuditLogListSchema>;
