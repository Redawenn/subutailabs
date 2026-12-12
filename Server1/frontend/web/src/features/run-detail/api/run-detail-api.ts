import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  artifactPreviewSchema,
  campaignTrialsSchema,
  runModelInsightsSchema,
  runTradesListSchema,
  runAnalyticsSchema,
  runPriceSeriesSchema,
  runDetailSchema,
  runEventsSessionResponseSchema
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;
export type AuthedFetchBlob = (path: string, options?: RequestInit) => Promise<Blob>;

export function getRunDetail(authedFetch: AuthedFetch, runId: string) {
  return authedFetch(`/api/v1/runs/${runId}`, { schema: runDetailSchema });
}

export function getRunAnalytics(authedFetch: AuthedFetch, runId: string, trialId?: number | null) {
  const query = new URLSearchParams();
  if (trialId !== null && trialId !== undefined) query.set("trial_id", String(trialId));
  const suffix = query.toString();
  return authedFetch(`/api/v1/runs/${runId}/analytics${suffix ? `?${suffix}` : ""}`, { schema: runAnalyticsSchema });
}

export function getRunModelInsights(authedFetch: AuthedFetch, runId: string, trialId?: number | null) {
  const query = new URLSearchParams();
  if (trialId !== null && trialId !== undefined) query.set("trial_id", String(trialId));
  const suffix = query.toString();
  return authedFetch(`/api/v1/runs/${runId}/model-insights${suffix ? `?${suffix}` : ""}`, { schema: runModelInsightsSchema });
}

export function getRunPriceSeries(authedFetch: AuthedFetch, runId: string, trialId?: number | null) {
  const query = new URLSearchParams();
  if (trialId !== null && trialId !== undefined) query.set("trial_id", String(trialId));
  const suffix = query.toString();
  return authedFetch(`/api/v1/runs/${runId}/price-series${suffix ? `?${suffix}` : ""}`, { schema: runPriceSeriesSchema });
}

export function getRunCampaignTrials(
  authedFetch: AuthedFetch,
  runId: string,
  params: { limit: number; offset: number; q: string; status_filter: string; gate_filter: string; sort: string }
) {
  const query = new URLSearchParams({
    limit: String(params.limit),
    offset: String(params.offset),
    q: params.q || "",
    status_filter: params.status_filter,
    gate_filter: params.gate_filter,
    sort: params.sort
  });
  return authedFetch(`/api/v1/runs/${runId}/campaign-trials?${query.toString()}`, { schema: campaignTrialsSchema });
}

export function createRunEventsSession(authedFetch: AuthedFetch, runId: string) {
  return authedFetch(`/api/v1/runs/${runId}/events/session`, { method: "POST", credentials: "include", schema: runEventsSessionResponseSchema });
}

export function getArtifactPreview(
  authedFetch: AuthedFetch,
  runId: string,
  artifactKey: string,
  trialId?: number | null
) {
  const query = new URLSearchParams({
    artifact_key: artifactKey,
    limit: "200"
  });
  if (trialId !== null && trialId !== undefined) query.set("trial_id", String(trialId));
  return authedFetch(`/api/v1/runs/${runId}/artifacts/preview?${query.toString()}`, { schema: artifactPreviewSchema });
}

export function downloadRunArtifact(authedFetchBlob: AuthedFetchBlob, runId: string, artifactKey: string) {
  return authedFetchBlob(`/api/v1/runs/${runId}/artifacts/download?artifact_key=${encodeURIComponent(artifactKey)}`, { method: "GET" });
}

export function downloadAllRunArtifacts(authedFetchBlob: AuthedFetchBlob, runId: string) {
  return authedFetchBlob(`/api/v1/runs/${runId}/artifacts/download-all`, { method: "GET" });
}

export function getRunTrades(
  authedFetch: AuthedFetch,
  runId: string,
  params: {
    q: string;
    side: "all" | "long" | "short";
    entry_from?: string;
    entry_to?: string;
    limit: number;
    offset: number;
    trial_id?: number | null;
  }
) {
  const query = new URLSearchParams({
    q: params.q || "",
    side: params.side,
    limit: String(params.limit),
    offset: String(params.offset)
  });
  if (params.entry_from) query.set("entry_from", params.entry_from);
  if (params.entry_to) query.set("entry_to", params.entry_to);
  if (params.trial_id !== null && params.trial_id !== undefined) query.set("trial_id", String(params.trial_id));
  return authedFetch(`/api/v1/runs/${runId}/trades?${query.toString()}`, { schema: runTradesListSchema });
}

export function exportRunTradesCsv(
  authedFetchBlob: AuthedFetchBlob,
  runId: string,
  params: { q: string; side: "all" | "long" | "short"; entry_from?: string; entry_to?: string; trial_id?: number | null }
) {
  const query = new URLSearchParams({
    q: params.q || "",
    side: params.side
  });
  if (params.entry_from) query.set("entry_from", params.entry_from);
  if (params.entry_to) query.set("entry_to", params.entry_to);
  if (params.trial_id !== null && params.trial_id !== undefined) query.set("trial_id", String(params.trial_id));
  return authedFetchBlob(`/api/v1/runs/${runId}/trades/export.csv?${query.toString()}`, { method: "GET" });
}
