import { type ApiFetchOptions } from "@/shared/lib/api";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import { runSummaryListSchema } from "@/shared/lib/schemas";
import {
  liveChartSnapshotSchema,
  liveControlResponseSchema,
  liveSessionCreateResponseSchema,
  liveSessionDetailSchema,
  liveSessionListSchema,
  liveSessionStreamSessionSchema
} from "@/shared/lib/schemas-live";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getLiveSessions(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/live-sessions", { schema: liveSessionListSchema });
}

export function getLiveSessionDetail(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}`, { schema: liveSessionDetailSchema });
}

export function createLiveSession(authedFetch: AuthedFetch, body: { source_run_id: string; session_name?: string }) {
  return authedFetch("/api/v1/live-sessions", {
    method: "POST",
    headers: { "Idempotency-Key": generateIdempotencyKey("live.sessions.create") },
    body: JSON.stringify(body),
    schema: liveSessionCreateResponseSchema
  });
}

export function stopLiveSession(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}/stop`, { method: "POST", schema: liveControlResponseSchema });
}

export function pauseLiveSession(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}/pause`, { method: "POST", schema: liveControlResponseSchema });
}

export function resumeLiveSession(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}/resume`, { method: "POST", schema: liveControlResponseSchema });
}

export function createLiveEventsSession(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}/events/session`, {
    method: "POST",
    schema: liveSessionStreamSessionSchema
  });
}

// Set up the stream-token cookie for the chart SSE (same pattern as events/session, different path).
export function createLiveChartSession(authedFetch: AuthedFetch, sessionId: string) {
  return authedFetch(`/api/v1/live-sessions/${sessionId}/chart/session`, {
    method: "POST",
    schema: liveSessionStreamSessionSchema
  });
}

// Chart history candles (tf=1s buffer / tf>=1m Binance klines). Returns {candles:[...]}.
export function getLiveChartHistory(
  authedFetch: AuthedFetch,
  sessionId: string,
  tf: string,
  limit = 300
) {
  const qs = `tf=${encodeURIComponent(tf)}&limit=${limit}`;
  return authedFetch(`/api/v1/live-sessions/${sessionId}/chart/history?${qs}`, {
    schema: liveChartSnapshotSchema
  });
}

// "Start Live" picker: list completed runs (that have a trained model).
export function getCompletedRunsForLive(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/runs?limit=300", { schema: runSummaryListSchema });
}
