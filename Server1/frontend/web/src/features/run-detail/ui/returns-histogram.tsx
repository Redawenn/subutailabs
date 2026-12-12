"use client";

import { useMemo } from "react";
import { type RunPriceSeries } from "@/shared/lib/schemas";
import { useChartTheme, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";
import { binValues, nearestBinIndex, type HistogramBin } from "../lib/histogram";

type ReturnsHistogramProps = {
  trades: RunPriceSeries["trades"];
  loading: boolean;
};

function mean(values: number[]): number {
  return values.reduce((acc, v) => acc + v, 0) / values.length;
}

// Distribution of trade net_bps. Diverging colors: <0 red, >0 green, the bucket containing 0 neutral.
// Break-even line (net=0) + mean line via markLine. Single axis.
function buildOption(netbps: number[], bins: HistogramBin[], theme: ChartTheme): EChartOption {
  const avg = mean(netbps);
  const zeroIdx = nearestBinIndex(bins, 0);
  const avgIdx = nearestBinIndex(bins, avg);
  return {
    grid: { left: 44, right: 16, top: 16, bottom: 40 },
    tooltip: {
      trigger: "item",
      formatter: (raw: unknown) => {
        const b = (raw as { data?: { info?: HistogramBin } }).data?.info;
        if (!b) return "";
        const pct = ((b.count / netbps.length) * 100).toFixed(1);
        return `[${b.from.toFixed(1)}, ${b.to.toFixed(1)}) bps<br/>${b.count} trade · %${pct}`;
      }
    },
    xAxis: {
      type: "category",
      data: bins.map((b) => b.center.toFixed(0)),
      name: "net bps",
      nameLocation: "middle",
      nameGap: 26,
      nameTextStyle: { color: theme.textMuted },
      axisLine: { lineStyle: { color: theme.axis } },
      axisTick: { show: false },
      axisLabel: { color: theme.textMuted }
    },
    yAxis: {
      type: "value",
      name: "trade",
      nameTextStyle: { color: theme.textMuted },
      axisLabel: { color: theme.textMuted },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    series: [
      {
        type: "bar",
        barCategoryGap: "6%",
        data: bins.map((b) => ({
          value: b.count,
          info: b,
          itemStyle: { color: b.to <= 0 ? theme.down : b.from >= 0 ? theme.up : theme.textMuted }
        })),
        markLine: {
          symbol: "none",
          data: [
            { xAxis: zeroIdx, lineStyle: { color: theme.axis, type: "dashed" }, label: { show: false } },
            {
              xAxis: avgIdx,
              lineStyle: { color: theme.accent },
              label: { formatter: `avg ${avg.toFixed(1)}`, color: theme.textMuted, position: "insideEndTop" }
            }
          ]
        }
      }
    ]
  };
}

export function ReturnsHistogram({ trades, loading }: ReturnsHistogramProps) {
  const theme = useChartTheme();
  const netbps = useMemo(
    () => trades.map((t) => Number(t.net_bps)).filter((v) => Number.isFinite(v)),
    [trades]
  );
  const bins = useMemo(() => binValues(netbps, 24), [netbps]);
  const option = useMemo(() => buildOption(netbps, bins, theme), [netbps, bins, theme]);
  if (loading) return <p className="muted">Loading the return distribution...</p>;
  if (netbps.length === 0) return <p className="muted">No trade data (the distribution cannot be shown).</p>;
  return <EChart option={option} height={260} />;
}
