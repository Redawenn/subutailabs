import { type ApiFetchOptions } from "@/shared/lib/api";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import {
  featureSetPreviewRequestSchema,
  featureSetPreviewResponseSchema,
  runEstimateProfileRequestSchema,
  runEstimateProfileResponseSchema,
  runCreateRequestSchema,
  runCreateResponseSchema,
  runLaunchPreviewSchema,
  savedDatasetListSchema,
  savedFeatureSetListSchema,
  savedLabelSetListSchema,
  savedModelListSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getSavedDatasets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/datasets", { schema: savedDatasetListSchema });
}

export function getSavedFeatureSets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/feature-sets", { schema: savedFeatureSetListSchema });
}

export function getSavedLabelSets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/label-sets", { schema: savedLabelSetListSchema });
}

export function getSavedModels(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/models", { schema: savedModelListSchema });
}

export function createRunFromPackage(
  authedFetch: AuthedFetch,
  payload: unknown,
  idempotencyKey?: string
) {
  const validated = runCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey || generateIdempotencyKey("runs.advanced") },
    body: JSON.stringify(validated),
    schema: runCreateResponseSchema
  });
}

export function previewRunFromPackage(authedFetch: AuthedFetch, payload: unknown) {
  const validated = runCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runLaunchPreviewSchema
  });
}

export function previewFeatureSetForRun(authedFetch: AuthedFetch, payload: unknown) {
  const validated = featureSetPreviewRequestSchema.parse(payload);
  return authedFetch("/api/v1/feature-sets/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: featureSetPreviewResponseSchema
  });
}

export function estimateRunProfile(authedFetch: AuthedFetch, payload: unknown) {
  const validated = runEstimateProfileRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/estimate-profile", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runEstimateProfileResponseSchema
  });
}
