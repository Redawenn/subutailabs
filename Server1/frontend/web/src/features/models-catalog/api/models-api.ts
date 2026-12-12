import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  savedModelCreateSchema,
  savedModelListSchema,
  savedModelPatchSchema,
  savedModelSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function listModels(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/models", { schema: savedModelListSchema });
}

export function createModel(authedFetch: AuthedFetch, payload: unknown) {
  const validated = savedModelCreateSchema.parse(payload);
  return authedFetch("/api/v1/models", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: savedModelSchema
  });
}

export function patchModel(authedFetch: AuthedFetch, modelId: string, payload: unknown) {
  const validated = savedModelPatchSchema.parse(payload);
  return authedFetch(`/api/v1/models/${modelId}`, {
    method: "PATCH",
    body: JSON.stringify(validated),
    schema: savedModelSchema
  });
}

export function deleteModel(authedFetch: AuthedFetch, modelId: string) {
  return authedFetch(`/api/v1/models/${modelId}`, { method: "DELETE" });
}
