import { type ApiFetchOptions } from "@/shared/lib/api";
import { runCreateResponseSchema, runSummaryListSchema } from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getRunsList(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/runs?limit=300", { schema: runSummaryListSchema });
}

export function cancelRun(authedFetch: AuthedFetch, runId: string) {
  return authedFetch(`/api/v1/runs/${runId}/cancel`, { method: "POST", schema: runCreateResponseSchema });
}
