function pad2(value: number): string {
  return String(value).padStart(2, "0");
}

function formatDate(date: Date): string {
  const day = pad2(date.getDate());
  const month = pad2(date.getMonth() + 1);
  const year = String(date.getFullYear());
  return `${day}.${month}.${year}`;
}

export function defaultBasicDateRanges() {
  const end = new Date();
  const trainStart = new Date(end);
  trainStart.setDate(end.getDate() - 180);
  const trainEnd = new Date(end);
  trainEnd.setDate(end.getDate() - 91);
  const backtestStart = new Date(end);
  backtestStart.setDate(end.getDate() - 90);
  const backtestEnd = new Date(end);
  backtestEnd.setDate(end.getDate() - 1);
  return {
    trainStartDate: formatDate(trainStart),
    trainEndDate: formatDate(trainEnd),
    backtestStartDate: formatDate(backtestStart),
    backtestEndDate: formatDate(backtestEnd)
  };
}

export function parseRequiredNumber(
  raw: string,
  fieldLabel: string,
  opts?: { min?: number; gt?: number; int?: boolean }
) {
  const text = String(raw || "").trim();
  if (!text) throw new Error(`${fieldLabel} is required.`);
  const value = Number(text);
  if (!Number.isFinite(value)) throw new Error(`${fieldLabel} must be a number.`);
  if (opts?.int && !Number.isInteger(value)) throw new Error(`${fieldLabel} must be an integer.`);
  if (opts?.min !== undefined && value < opts.min) throw new Error(`${fieldLabel} must be at least ${opts.min}.`);
  if (opts?.gt !== undefined && value <= opts.gt) throw new Error(`${fieldLabel} must be greater than ${opts.gt}.`);
  return value;
}

export function expectedModelObjective(outputFormat: string): string {
  const normalized = String(outputFormat || "").trim().toLowerCase();
  if (normalized === "regression") return "regression";
  if (normalized === "binary_classification") return "binary_classification";
  return "multiclass_classification";
}

export function readCapabilityBool(capabilities: Record<string, unknown> | null | undefined, key: string): boolean {
  const value = capabilities ? capabilities[key] : undefined;
  if (typeof value === "boolean") return value;
  const normalized = String(value || "").trim().toLowerCase();
  return normalized === "true" || normalized === "1" || normalized === "yes" || normalized === "on";
}

export function isLabelHorizonCompatible(labelSpec: unknown, datasetTimeframe: string): boolean {
  const bars5m = readLabelHorizonBars(labelSpec);
  const tfMinutes = timeframeMinutes(datasetTimeframe);
  if (!bars5m || !tfMinutes) return false;
  const horizonMinutes = bars5m * 5;
  return horizonMinutes % tfMinutes === 0;
}

export function formatRows(value: number): string {
  return new Intl.NumberFormat("en-US").format(value || 0);
}

export function formatRelativeTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) return value;
  const diffMs = parsed.valueOf() - Date.now();
  const absMs = Math.abs(diffMs);
  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (absMs < hour) return rtf.format(Math.round(diffMs / minute), "minute");
  if (absMs < day) return rtf.format(Math.round(diffMs / hour), "hour");
  return rtf.format(Math.round(diffMs / day), "day");
}

export function formatPreviewCell(value: unknown): string {
  if (value === null || value === undefined) return "-";
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

export function formatComplexityTier(value: string): string {
  const normalized = String(value || "").trim().toLowerCase();
  if (normalized === "low") return "Low";
  if (normalized === "medium") return "Medium";
  if (normalized === "high") return "High";
  return "-";
}

const TIMEFRAME_TO_MINUTES: Record<string, number> = {
  "5m": 5,
  "10m": 10,
  "15m": 15,
  "30m": 30,
  "1h": 60,
  "4h": 240,
  "1d": 1440
};

function timeframeMinutes(timeframe: string): number | null {
  const key = String(timeframe || "").trim().toLowerCase();
  return TIMEFRAME_TO_MINUTES[key] ?? null;
}

function readLabelHorizonBars(labelSpec: unknown): number | null {
  if (!labelSpec || typeof labelSpec !== "object" || Array.isArray(labelSpec)) return null;
  const raw = (labelSpec as Record<string, unknown>).horizon_bars;
  const value = Number(raw);
  if (!Number.isFinite(value) || !Number.isInteger(value) || value <= 0) return null;
  return value;
}
