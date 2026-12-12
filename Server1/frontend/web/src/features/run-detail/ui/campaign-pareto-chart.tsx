"use client";

import { useMemo } from "react";
import { type RunAnalytics } from "@/shared/lib/schemas";
import { useChartTheme, withAlpha, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

type ParetoPoint = NonNullable<RunAnalytics["campaign"]>["pareto"][number];

type CampaignParetoChartProps = {
  pareto: ParetoPoint[];
  selectedTrialId: number | null;
  onSelectTrialId: (value: number | null) => void;
};

type PlotPoint = { trialId: number; meanNet: number; worstFold: number; tradeCount: number | null };

function toPlotPoints(pareto: ParetoPoint[]): PlotPoint[] {
  const items: PlotPoint[] = [];
  for (const row of pareto) {
    const trialId = row.trial_id;
    const meanNet = Number(row.values?.[0]);
    const worstFold = Number(row.values?.[1]);
    if (trialId === null || trialId === undefined || !Number.isFinite(meanNet) || !Number.isFinite(worstFold)) continue;
    const tradeCount = Number.isFinite(Number(row.values?.[2])) ? Number(row.values?.[2]) : null;
    items.push({ trialId: Number(trialId), meanNet, worstFold, tradeCount });
  }
  return items;
}

// Pareto front: the trade-off between return (X: mean_net) and worst-fold robustness (Y: worst_fold).
// Clicking a point selects the trial; the selected point is larger + outlined. A single scatter series.
function buildOption(points: PlotPoint[], selectedTrialId: number | null, theme: ChartTheme): EChartOption {
  const data = points.map((p) => {
    const selected = selectedTrialId !== null && p.trialId === Number(selectedTrialId);
    return {
      value: [p.meanNet, p.worstFold],
      symbolSize: selected ? 18 : 10,
      itemStyle: selected
        ? { color: theme.accent, borderColor: theme.text, borderWidth: 2 }
        : { color: withAlpha(theme.accent, 0.75) },
      info: p
    };
  });
  return {
    grid: { left: 60, right: 20, top: 16, bottom: 48 },
    tooltip: {
      trigger: "item",
      formatter: (raw: unknown) => {
        const p = (raw as { data?: { info?: PlotPoint } }).data?.info;
        if (!p) return "";
        const tc = p.tradeCount === null ? "" : ` · trades ${p.tradeCount}`;
        return `T${p.trialId} · mean_net ${p.meanNet.toFixed(2)} bps · worst_fold ${p.worstFold.toFixed(2)} bps${tc}`;
      }
    },
    xAxis: {
      type: "value",
      scale: true,
      name: "Mean Net (bps) →",
      nameLocation: "middle",
      nameGap: 28,
      nameTextStyle: { color: theme.textMuted },
      axisLine: { lineStyle: { color: theme.axis } },
      axisLabel: { color: theme.textMuted },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    yAxis: {
      type: "value",
      scale: true,
      name: "Worst Fold (bps) ↑",
      nameTextStyle: { color: theme.textMuted },
      axisLine: { lineStyle: { color: theme.axis } },
      axisLabel: { color: theme.textMuted },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    series: [
      {
        type: "scatter",
        data,
        markLine: {
          symbol: "none",
          label: { show: false },
          lineStyle: { color: theme.axis, type: "dashed" },
          data: [{ xAxis: 0 }, { yAxis: 0 }]
        }
      }
    ]
  };
}

export function CampaignParetoChart({ pareto, selectedTrialId, onSelectTrialId }: CampaignParetoChartProps) {
  const theme = useChartTheme();
  const points = useMemo(() => toPlotPoints(pareto), [pareto]);
  const option = useMemo(() => buildOption(points, selectedTrialId, theme), [points, selectedTrialId, theme]);
  const onEvents = useMemo(
    () => ({
      click: (raw: unknown) => {
        const info = (raw as { data?: { info?: PlotPoint } }).data?.info;
        if (info) onSelectTrialId(info.trialId);
      }
    }),
    [onSelectTrialId]
  );

  if (points.length === 0) {
    return <p className="muted">No Pareto data (the campaign optimization did not produce a Pareto front).</p>;
  }
  return (
    <div className="campaign-performance-chart">
      <EChart option={option} height={300} onEvents={onEvents} />
      <p className="muted">
        Pareto front: the trade-off between return (X) and worst-fold robustness (Y). {points.length} models. Click a point →
        select the trial.
      </p>
    </div>
  );
}
