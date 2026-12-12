import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  savedLabelSetCreateSchema,
  savedLabelSetListSchema,
  savedLabelSetPatchSchema,
  savedLabelSetSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function listLabelSets(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/label-sets", { schema: savedLabelSetListSchema });
}

export function createLabelSet(authedFetch: AuthedFetch, payload: unknown) {
  const validated = savedLabelSetCreateSchema.parse(payload);
  return authedFetch("/api/v1/label-sets", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: savedLabelSetSchema
  });
}

export function patchLabelSet(authedFetch: AuthedFetch, labelSetId: string, payload: unknown) {
  const validated = savedLabelSetPatchSchema.parse(payload);
  return authedFetch(`/api/v1/label-sets/${labelSetId}`, {
    method: "PATCH",
    body: JSON.stringify(validated),
    schema: savedLabelSetSchema
  });
}

export function deleteLabelSet(authedFetch: AuthedFetch, labelSetId: string) {
  return authedFetch(`/api/v1/label-sets/${labelSetId}`, { method: "DELETE" });
}
