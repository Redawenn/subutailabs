// Chart-specific timeframe list. shared/lib/timeframe.ts (the MODEL TF list: 5m..4h)
// was DELIBERATELY NOT CHANGED; the chart also supports 1s/1m and keeps a separate list +
// tf->ms map so the model selector is not broken.
export const CHART_TIMEFRAMES = ["1s", "1m", "5m", "15m", "30m", "1h", "4h"] as const;
export type ChartTimeframe = (typeof CHART_TIMEFRAMES)[number];

const TF_MS: Record<ChartTimeframe, number> = {
  "1s": 1_000,
  "1m": 60_000,
  "5m": 300_000,
  "15m": 900_000,
  "30m": 1_800_000,
  "1h": 3_600_000,
  "4h": 14_400_000
};

export function chartTfToMs(tf: ChartTimeframe): number {
  return TF_MS[tf] ?? 1_000;
}

export function isChartTimeframe(value: string): value is ChartTimeframe {
  return (CHART_TIMEFRAMES as readonly string[]).includes(value);
}
