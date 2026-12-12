import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  savedDatasetCreateSchema,
  savedDatasetListSchema,
  savedDatasetPatchSchema,
  savedDatasetSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function listDatasets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/datasets", { schema: savedDatasetListSchema });
}

export function createDataset(authedFetch: AuthedFetch, payload: unknown) {
  const validated = savedDatasetCreateSchema.parse(payload);
  return authedFetch("/api/v1/datasets", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: savedDatasetSchema
  });
}

export function patchDataset(authedFetch: AuthedFetch, datasetId: string, payload: unknown) {
  const validated = savedDatasetPatchSchema.parse(payload);
  return authedFetch(`/api/v1/datasets/${datasetId}`, {
    method: "PATCH",
    body: JSON.stringify(validated),
    schema: savedDatasetSchema
  });
}

export function deleteDataset(authedFetch: AuthedFetch, datasetId: string) {
  return authedFetch(`/api/v1/datasets/${datasetId}`, { method: "DELETE" });
}
