import { ProgressBar, type ProgressTone } from "@/shared/ui/ds";

function clampPct(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.max(0, Math.min(100, value));
}

function progressTone(status: string | null | undefined): ProgressTone {
  const normalized = String(status || "").trim().toLowerCase();
  if (normalized === "completed") return "green";
  if (normalized === "failed") return "red";
  if (normalized === "queued" || normalized === "created" || normalized === "processing") return "amber";
  return "blue";
}

export function RunProgressBar({
  progressPct,
  status
}: {
  progressPct: number | null | undefined;
  status?: string | null;
}) {
  const value = clampPct(Number(progressPct ?? 0));
  return <ProgressBar value={value} tone={progressTone(status)} showLabel labelFirst style={{ width: "100%" }} />;
}
