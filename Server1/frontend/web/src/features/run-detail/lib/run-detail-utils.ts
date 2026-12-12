import { PREVIEWABLE_ARTIFACT_TYPES } from "../constants";
import { type RunArtifact, type RunEvent } from "@/shared/lib/schemas";

export function isPreviewableArtifact(artifact: RunArtifact): boolean {
  const artifactType = String(artifact.artifact_type || "").trim().toLowerCase();
  return PREVIEWABLE_ARTIFACT_TYPES.has(artifactType);
}

export function mergeEvent(events: RunEvent[], incoming: RunEvent): RunEvent[] {
  if (events.some((event) => event.id === incoming.id || event.event_id === incoming.event_id)) {
    return events;
  }
  return [...events, incoming].sort((a, b) => a.id - b.id);
}

export function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

export function asNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  return null;
}

export function asInt(value: unknown): number | null {
  const num = asNumber(value);
  if (num === null) return null;
  return Math.trunc(num);
}

export function formatFixed(value: unknown, digits = 2): string {
  const num = asNumber(value);
  return num === null ? "-" : num.toFixed(digits);
}

export function formatInt(value: unknown): string {
  const num = asInt(value);
  return num === null ? "-" : num.toLocaleString("en-US");
}

export function formatRatioPercent(value: unknown, digits = 2): string {
  const num = asNumber(value);
  if (num === null) return "-";
  return `${(num * 100.0).toFixed(digits)}%`;
}

export function formatBpsPercent(value: unknown, digits = 2): string {
  const num = asNumber(value);
  if (num === null) return "-";
  const pct = num / 100.0;
  return `${pct.toFixed(digits)}% (${num.toFixed(2)} bps)`;
}

export function formatBpsAsPct(value: unknown, digits = 2): string {
  const num = asNumber(value);
  if (num === null) return "-";
  return `${(num / 100.0).toFixed(digits)}%`;
}

export function formatPercent(value: unknown, digits = 2): string {
  const num = asNumber(value);
  return num === null ? "-" : `${num.toFixed(digits)}%`;
}

export function formatDays(value: unknown, digits = 1): string {
  const num = asNumber(value);
  return num === null ? "-" : `${num.toFixed(digits)}d`;
}

export function formatQuote(value: unknown, symbol = "USDT"): string {
  const num = asNumber(value);
  if (num === null) return "-";
  return `${num.toFixed(2)} ${symbol}`;
}

export function formatMinutes(value: unknown): string {
  const num = asNumber(value);
  if (num === null) return "-";
  if (num < 60) return `${num.toFixed(1)}m`;
  const hours = Math.floor(num / 60);
  const minutes = num - hours * 60;
  return `${hours}h ${minutes.toFixed(1)}m`;
}
