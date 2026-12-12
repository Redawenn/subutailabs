import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  runCompilePreviewRequestSchema,
  runCompilePreviewResponseSchema,
  featureSetPreviewRequestSchema,
  featureSetPreviewResponseSchema,
  indicatorCatalogListSchema,
  savedDatasetListSchema,
  savedFeatureSetCreateSchema,
  savedFeatureSetListSchema,
  savedFeatureSetPatchSchema,
  savedFeatureSetSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function listFeatureSets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/feature-sets", { schema: savedFeatureSetListSchema });
}

export function listPreviewDatasets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/datasets", { schema: savedDatasetListSchema });
}

export async function getFeatureSet(authedFetch: AuthedFetch, featureSetId: string) {
  const list = await listFeatureSets(authedFetch);
  const found = list.find((item) => item.id === featureSetId);
  if (!found) {
    throw new Error("Feature set not found.");
  }
  return found;
}

export function createFeatureSet(authedFetch: AuthedFetch, payload: unknown) {
  const validated = savedFeatureSetCreateSchema.parse(payload);
  return authedFetch("/api/v1/feature-sets", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: savedFeatureSetSchema
  });
}

export function patchFeatureSet(authedFetch: AuthedFetch, featureSetId: string, payload: unknown) {
  const validated = savedFeatureSetPatchSchema.parse(payload);
  return authedFetch(`/api/v1/feature-sets/${featureSetId}`, {
    method: "PATCH",
    body: JSON.stringify(validated),
    schema: savedFeatureSetSchema
  });
}

export function compilePreview(authedFetch: AuthedFetch, payload: unknown) {
  const validated = runCompilePreviewRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/compile-preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runCompilePreviewResponseSchema
  });
}

export function previewFeatureSet(authedFetch: AuthedFetch, payload: unknown) {
  const validated = featureSetPreviewRequestSchema.parse(payload);
  return authedFetch("/api/v1/feature-sets/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: featureSetPreviewResponseSchema
  });
}

export function deleteFeatureSet(authedFetch: AuthedFetch, featureSetId: string) {
  return authedFetch(`/api/v1/feature-sets/${featureSetId}`, { method: "DELETE" });
}

export function listIndicatorCatalog(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/feature-sets/indicator-catalog", { schema: indicatorCatalogListSchema });
}
