"use client";

import { useMemo } from "react";
import { type RunPriceSeries } from "@/shared/lib/schemas";
import { useChartTheme, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

type TradesPriceChartProps = {
  points: RunPriceSeries["points"];
  trades: RunPriceSeries["trades"];
  loading: boolean;
};

type Trade = RunPriceSeries["trades"][number];

function tradeTooltip(p: { data?: { info?: Trade } }): string {
  const t = p.data?.info;
  if (!t) return "";
  return `${t.side} · entry ${t.entry_price} · exit ${t.exit_price} · net ${Number(t.net_bps).toFixed(2)} bps`;
}

// Price line (accent) + entry (long ▲ / short ▼) and exit (○) markers + dashed connectors.
// Single price axis. Price: axis crosshair; markers: per-series item tooltip (trade details).
function buildOption(points: TradesPriceChartProps["points"], trades: Trade[], theme: ChartTheme): EChartOption {
  const netColor = (net: number) => (net > 0 ? theme.up : net < 0 ? theme.down : theme.textMuted);
  const priceData = points.map((p) => [p.timestamp_ms, p.close]);
  const entries = trades.map((t) => {
    const isLong = String(t.side).toLowerCase() === "long";
    return {
      value: [t.entry_ts_ms, t.entry_price],
      symbol: "triangle",
      symbolRotate: isLong ? 0 : 180,
      symbolSize: 11,
      itemStyle: { color: isLong ? theme.up : theme.down },
      info: t
    };
  });
  const exits = trades
    .filter((t) => Number.isFinite(t.exit_ts_ms))
    .map((t) => ({
      value: [t.exit_ts_ms, t.exit_price],
      symbol: "circle",
      symbolSize: 8,
      itemStyle: { color: theme.surface, borderColor: netColor(t.net_bps), borderWidth: 2 },
      info: t
    }));
  const links = trades.map((t) => [
    { coord: [t.entry_ts_ms, t.entry_price], lineStyle: { color: netColor(t.net_bps) } },
    { coord: [t.exit_ts_ms, t.exit_price] }
  ]);

  return {
    grid: { left: 64, right: 16, top: 12, bottom: 44 },
    tooltip: { trigger: "axis", axisPointer: { type: "cross" }, valueFormatter: (v: unknown) => Number(v).toFixed(2) },
    xAxis: { type: "time", axisLine: { lineStyle: { color: theme.axis } }, axisLabel: { color: theme.textMuted } },
    yAxis: {
      type: "value",
      scale: true,
      axisLabel: { color: theme.textMuted },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 16, bottom: 4 }],
    series: [
      {
        name: "Price",
        type: "line",
        data: priceData,
        showSymbol: false,
        lineStyle: { width: 1.5, color: theme.accent },
        itemStyle: { color: theme.accent },
        markLine: { symbol: "none", label: { show: false }, data: links, lineStyle: { type: "dashed", opacity: 0.7 } }
      },
      { name: "Entry", type: "scatter", data: entries, z: 10, tooltip: { trigger: "item", formatter: tradeTooltip } },
      { name: "Exit", type: "scatter", data: exits, z: 10, tooltip: { trigger: "item", formatter: tradeTooltip } }
    ]
  };
}

export function TradesPriceChart({ points, trades, loading }: TradesPriceChartProps) {
  const theme = useChartTheme();
  const option = useMemo(() => buildOption(points, trades, theme), [points, trades, theme]);
  if (loading) return <p className="muted">Loading the price chart...</p>;
  if (points.length < 2) return <p className="muted">No price series (no price data was produced for this run).</p>;
  return (
    <div className="trades-price-chart">
      <EChart option={option} height={360} />
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 6 }}>
        <span className="muted">Blue: price</span>
        <span className="muted">Green ▲ long entry</span>
        <span className="muted">Red ▼ short entry</span>
        <span className="muted">○ exit</span>
      </div>
    </div>
  );
}
