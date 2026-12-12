import { type ApiFetchOptions } from "@/shared/lib/api";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import {
  basicRuleBasedRunCreateRequestSchema,
  basicRunCreateRequestSchema,
  basicRunOptionsSchema,
  runCreateResponseSchema,
  runLaunchPreviewSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getBasicRunOptions(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/runs/basic/options", { schema: basicRunOptionsSchema });
}

export function createBasicRun(
  authedFetch: AuthedFetch,
  payload: unknown,
  idempotencyKey?: string
) {
  const validated = basicRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/basic", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey || generateIdempotencyKey("runs.basic") },
    body: JSON.stringify(validated),
    schema: runCreateResponseSchema
  });
}

export function previewBasicRun(authedFetch: AuthedFetch, payload: unknown) {
  const validated = basicRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/basic/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runLaunchPreviewSchema
  });
}

export function createBasicRuleBasedRun(
  authedFetch: AuthedFetch,
  payload: unknown,
  idempotencyKey?: string
) {
  const validated = basicRuleBasedRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/basic/rule-based", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey || generateIdempotencyKey("runs.basic.rule-based") },
    body: JSON.stringify(validated),
    schema: runCreateResponseSchema
  });
}

export function previewBasicRuleBasedRun(authedFetch: AuthedFetch, payload: unknown) {
  const validated = basicRuleBasedRunCreateRequestSchema.parse(payload);
  return authedFetch("/api/v1/runs/basic/rule-based/preview", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: runLaunchPreviewSchema
  });
}
