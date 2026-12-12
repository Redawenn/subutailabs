"use client";

import { useMemo } from "react";
import { useChartTheme, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

export type SignalsTimelineData = {
  prediction: Array<number | null>;
  target: Array<number | null>;
  price: Array<number | null>;
  expectedNet: Array<number | null>;
};

// Signal timeline: three stacked panels share the SAME x axis (NOT dual-axis, dataviz rule):
// (0) prediction+target lines (bps), (1) price line (separate scale) — if available, (2) expected-net
// bars (pos green / neg red). The cross cursor is synced across all panels with axisPointer.link.
function buildOption(d: SignalsTimelineData, theme: ChartTheme): EChartOption {
  const n = Math.max(d.prediction.length, d.target.length, d.expectedNet.length, d.price.length);
  const cats = Array.from({ length: n }, (_, i) => String(i));
  const hasPrice = d.price.some((v) => v !== null && v !== undefined);
  const blue = theme.series[0];
  const violet = theme.series[4];
  const barsIdx = hasPrice ? 2 : 1;

  const catAxis = (gridIndex: number) => ({
    type: "category" as const,
    data: cats,
    gridIndex,
    boundaryGap: gridIndex === barsIdx,
    axisLine: { lineStyle: { color: theme.axis } },
    axisTick: { show: false },
    axisLabel: { show: false }
  });
  const valAxis = (gridIndex: number) => ({
    type: "value" as const,
    gridIndex,
    scale: true,
    axisLabel: { color: theme.textMuted },
    splitLine: { lineStyle: { color: theme.grid } }
  });

  const grids = hasPrice
    ? [
        { left: 56, right: 16, top: "8%", height: "38%" },
        { left: 56, right: 16, top: "52%", height: "18%" },
        { left: 56, right: 16, top: "76%", height: "18%" }
      ]
    : [
        { left: 56, right: 16, top: "8%", height: "56%" },
        { left: 56, right: 16, top: "74%", height: "20%" }
      ];
  const idxs = hasPrice ? [0, 1, 2] : [0, 1];

  const series: Record<string, unknown>[] = [
    { name: "Prediction", type: "line", xAxisIndex: 0, yAxisIndex: 0, data: d.prediction, showSymbol: false, connectNulls: true, lineStyle: { width: 2, color: blue }, itemStyle: { color: blue } },
    { name: "Target", type: "line", xAxisIndex: 0, yAxisIndex: 0, data: d.target, showSymbol: false, connectNulls: true, lineStyle: { width: 2, color: violet }, itemStyle: { color: violet } }
  ];
  if (hasPrice) {
    series.push({ name: "Price", type: "line", xAxisIndex: 1, yAxisIndex: 1, data: d.price, showSymbol: false, connectNulls: true, lineStyle: { width: 1.5, color: theme.textMuted }, itemStyle: { color: theme.textMuted } });
  }
  series.push({
    name: "Expected Net",
    type: "bar",
    xAxisIndex: barsIdx,
    yAxisIndex: barsIdx,
    itemStyle: { color: theme.textMuted },
    data: d.expectedNet.map((v) => ({ value: v ?? 0, itemStyle: { color: (v ?? 0) >= 0 ? theme.up : theme.down } }))
  });

  return {
    grid: grids,
    legend: { data: hasPrice ? ["Prediction", "Target", "Price", "Expected Net"] : ["Prediction", "Target", "Expected Net"], top: 0, textStyle: { color: theme.textMuted } },
    tooltip: { trigger: "axis", axisPointer: { type: "cross" }, valueFormatter: (v: unknown) => (v === null || v === undefined ? "-" : Number(v).toFixed(3)) },
    axisPointer: { link: [{ xAxisIndex: idxs }] },
    xAxis: idxs.map(catAxis),
    yAxis: idxs.map(valAxis),
    series
  };
}

export function SignalsTimelineChart(props: SignalsTimelineData) {
  const theme = useChartTheme();
  const option = useMemo(() => buildOption(props, theme), [props, theme]);
  return <EChart option={option} height={380} />;
}
