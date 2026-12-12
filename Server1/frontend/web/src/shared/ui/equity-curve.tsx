"use client";

import { useMemo } from "react";
import type { EquityCurvePoint } from "@/shared/lib/schemas";
import { useChartTheme, withAlpha, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

// Equity curve: strategy (filled accent line) vs Buy & Hold benchmark (dashed gray reference).
// Single axis (both in %), tooltip(cross), light inside-zoom. Dark mode from the theme tokens.
function buildOption(points: EquityCurvePoint[], theme: ChartTheme): EChartOption {
  const idx = points.map((_, i) => String(i));
  const equity = points.map((p) => p.equity_pct);
  const hasBench = points.some((p) => p.benchmark_pct !== null && p.benchmark_pct !== undefined);
  const bench = points.map((p) => (p.benchmark_pct ?? null));
  const pct = (v: unknown) => (v === null || v === undefined ? "-" : `${Number(v).toFixed(2)}%`);

  const series: Record<string, unknown>[] = [
    {
      name: "Strategy",
      type: "line",
      data: equity,
      showSymbol: false,
      lineStyle: { width: 2, color: theme.accent },
      itemStyle: { color: theme.accent },
      areaStyle: { color: withAlpha(theme.accent, 0.12) }
    }
  ];
  if (hasBench) {
    series.push({
      name: "Buy & Hold",
      type: "line",
      data: bench,
      showSymbol: false,
      lineStyle: { width: 2, type: "dashed", color: theme.textMuted },
      itemStyle: { color: theme.textMuted }
    });
  }

  return {
    grid: { left: 52, right: 16, top: hasBench ? 30 : 12, bottom: 22 },
    legend: hasBench
      ? { data: ["Strategy", "Buy & Hold"], top: 0, textStyle: { color: theme.textMuted } }
      : undefined,
    tooltip: { trigger: "axis", axisPointer: { type: "cross" }, valueFormatter: pct },
    xAxis: {
      type: "category",
      data: idx,
      boundaryGap: false,
      axisLine: { lineStyle: { color: theme.axis } },
      axisTick: { show: false },
      axisLabel: { show: false }
    },
    yAxis: {
      type: "value",
      scale: true,
      axisLabel: { color: theme.textMuted, formatter: "{value}%" },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    dataZoom: [{ type: "inside" }],
    series
  };
}

export function EquityCurve({ points }: { points: EquityCurvePoint[] }) {
  const theme = useChartTheme();
  const option = useMemo(() => buildOption(points, theme), [points, theme]);
  if (points.length < 1) {
    return <div className="empty-chart">The chart appears when completed runs are ready.</div>;
  }
  return <EChart option={option} height={280} className="equity-chart" />;
}
