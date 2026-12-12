import { type ApiFetchOptions } from "@/shared/lib/api";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import {
  ruleBasedRunCreateRequestSchema,
  runCreateResponseSchema,
  runLaunchPreviewSchema,
  savedStrategyListSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getSavedStrategies(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/strategies", { schema: savedStrategyListSchema });
}

export function createRuleBasedRun(
  authedFetch: AuthedFetch,
  payload: unknown,
  idempotencyKey?: string
) {
  const validated = ruleBasedRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/rule-based", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey || generateIdempotencyKey("runs.rule-based") },
    body: JSON.stringify(validated),
    schema: runCreateResponseSchema
  });
}

export function previewRuleBasedRun(authedFetch: AuthedFetch, payload: unknown) {
  const validated = ruleBasedRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/rule-based/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runLaunchPreviewSchema
  });
}
