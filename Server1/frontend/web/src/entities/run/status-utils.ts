import type { RunSummary } from "@/shared/lib/schemas";

export const TERMINAL_RUN_STATES = new Set(["completed", "failed", "canceled"]);
export const ACTIVE_RUN_STATES = new Set(["queued", "running", "uploading_results"]);

export function getStatusTone(status: string): "success" | "error" | "warning" | "info" | "neutral" {
  if (status === "completed") {
    return "success";
  }
  if (status === "failed") {
    return "error";
  }
  if (status === "running" || status === "uploading_results") {
    return "info";
  }
  if (status === "queued") {
    return "warning";
  }
  return "neutral";
}

export function formatRelativeTime(isoValue: string | null | undefined): string {
  const raw = String(isoValue || "").trim();
  if (!raw) {
    return "-";
  }
  const date = new Date(raw);
  if (Number.isNaN(date.valueOf())) {
    return raw;
  }
  const deltaMs = Date.now() - date.valueOf();
  const deltaMin = Math.round(deltaMs / 60000);
  if (Math.abs(deltaMin) < 1) {
    return "now";
  }
  if (Math.abs(deltaMin) < 60) {
    return `${deltaMin}m`;
  }
  const deltaHour = Math.round(deltaMin / 60);
  if (Math.abs(deltaHour) < 24) {
    return `${deltaHour}h`;
  }
  const deltaDay = Math.round(deltaHour / 24);
  return `${deltaDay}d`;
}

export function sortRunsByRequestedAt(runs: RunSummary[]): RunSummary[] {
  return [...runs].sort((a, b) => {
    const aTime = new Date(a.requested_at).valueOf();
    const bTime = new Date(b.requested_at).valueOf();
    return bTime - aTime;
  });
}
