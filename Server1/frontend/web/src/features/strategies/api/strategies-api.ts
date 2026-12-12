import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  savedDatasetListSchema,
  savedFeatureSetListSchema,
  savedStrategyCreateSchema,
  savedStrategyListSchema,
  savedStrategyPatchSchema,
  savedStrategySchema,
  strategyPreviewRequestSchema,
  strategyPreviewResponseSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function listStrategies(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/strategies", { schema: savedStrategyListSchema });
}

export function listStrategyDatasets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/datasets", { schema: savedDatasetListSchema });
}

export function listStrategyFeatureSets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/feature-sets", { schema: savedFeatureSetListSchema });
}

export async function getStrategy(authedFetch: AuthedFetch, strategyId: string) {
  const list = await listStrategies(authedFetch);
  const found = list.find((item) => item.id === strategyId);
  if (!found) {
    throw new Error("Strategy not found.");
  }
  return found;
}

export function previewStrategy(authedFetch: AuthedFetch, payload: unknown) {
  const validated = strategyPreviewRequestSchema.parse(payload);
  return authedFetch("/api/v1/strategies/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: strategyPreviewResponseSchema
  });
}

export function createStrategy(authedFetch: AuthedFetch, payload: unknown) {
  const validated = savedStrategyCreateSchema.parse(payload);
  return authedFetch("/api/v1/strategies", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: savedStrategySchema
  });
}

export function patchStrategy(authedFetch: AuthedFetch, strategyId: string, payload: unknown) {
  const validated = savedStrategyPatchSchema.parse(payload);
  return authedFetch(`/api/v1/strategies/${strategyId}`, {
    method: "PATCH",
    body: JSON.stringify(validated),
    schema: savedStrategySchema
  });
}

export function deleteStrategy(authedFetch: AuthedFetch, strategyId: string) {
  return authedFetch(`/api/v1/strategies/${strategyId}`, { method: "DELETE" });
}
