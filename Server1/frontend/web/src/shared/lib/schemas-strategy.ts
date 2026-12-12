import { z } from "zod";
import { timeframeSchema } from "./timeframe";

const unknownRecordSchema = z.record(z.string(), z.unknown());

export const savedStrategySchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().nullable().optional(),
  dataset_id: z.string(),
  dataset_name: z.string().nullable().optional(),
  feature_set_id: z.string(),
  feature_set_name: z.string().nullable().optional(),
  timeframe: timeframeSchema,
  direction: z.enum(["long_only", "short_only", "long_short"]),
  entry_rules: z.array(unknownRecordSchema),
  exit_rules: z.array(unknownRecordSchema),
  required_features: z.array(z.string()),
  canonical_strategy_hash: z.string(),
  schema_version: z.number(),
  op_catalog_version: z.number(),
  status: z.enum(["ready"]),
  created_at: z.string(),
  updated_at: z.string()
});

export const savedStrategyCreateSchema = z.object({
  name: z.string().min(1).max(128),
  description: z.string().max(1000).optional().nullable(),
  dataset_id: z.string(),
  feature_set_id: z.string(),
  direction: z.enum(["long_only", "short_only", "long_short"]),
  entry_rules: z.array(unknownRecordSchema),
  exit_rules: z.array(unknownRecordSchema)
});

export const savedStrategyPatchSchema = savedStrategyCreateSchema.partial();
export const savedStrategyListSchema = z.array(savedStrategySchema);

export const strategyPreviewRequestSchema = z.object({
  dataset_id: z.string(),
  feature_set_id: z.string(),
  direction: z.enum(["long_only", "short_only", "long_short"]),
  entry_rules: z.array(unknownRecordSchema),
  exit_rules: z.array(unknownRecordSchema)
});

export const strategyPreviewResponseSchema = z.object({
  direction: z.enum(["long_only", "short_only", "long_short"]),
  required_features: z.array(z.string()),
  canonical_strategy_hash: z.string(),
  schema_version: z.number(),
  op_catalog_version: z.number(),
  validation: z.object({
    status: z.enum(["valid", "invalid"]),
    checks: z.array(z.object({
      key: z.string(),
      label: z.string(),
      status: z.enum(["passed", "failed"]),
      message: z.string().nullable().optional()
    }))
  })
});
