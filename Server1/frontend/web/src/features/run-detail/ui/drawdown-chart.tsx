"use client";

import { useMemo } from "react";
import { type EquityCurvePoint } from "@/shared/lib/schemas";
import { useChartTheme, withAlpha, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

type DrawdownChartProps = {
  points: EquityCurvePoint[];
};

// Underwater (drawdown) chart: shows how far equity is below its previous peak
// (drawdown_pct, <= 0) over time as a filled red area. Single series, single axis.
function buildOption(dd: number[], theme: ChartTheme): EChartOption {
  return {
    grid: { left: 52, right: 16, top: 12, bottom: 22 },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "line" },
      valueFormatter: (v: unknown) => (v === null || v === undefined ? "-" : `${Number(v).toFixed(2)}%`)
    },
    xAxis: {
      type: "category",
      data: dd.map((_, i) => String(i)),
      boundaryGap: false,
      axisLine: { lineStyle: { color: theme.axis } },
      axisTick: { show: false },
      axisLabel: { show: false }
    },
    yAxis: {
      type: "value",
      max: 0,
      axisLabel: { color: theme.textMuted, formatter: "{value}%" },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    series: [
      {
        name: "Drawdown",
        type: "line",
        data: dd,
        showSymbol: false,
        lineStyle: { width: 1.5, color: theme.down },
        itemStyle: { color: theme.down },
        areaStyle: { color: withAlpha(theme.down, 0.15) }
      }
    ]
  };
}

export function DrawdownChart({ points }: DrawdownChartProps) {
  const theme = useChartTheme();
  const dd = useMemo(
    () => points.map((p) => (typeof p.drawdown_pct === "number" ? p.drawdown_pct : 0)),
    [points]
  );
  const option = useMemo(() => buildOption(dd, theme), [dd, theme]);
  if (points.length < 1 || dd.every((v) => v === 0)) {
    return <p className="muted">No drawdown data.</p>;
  }
  return <EChart option={option} height={180} className="drawdown-chart" />;
}
