"use client";

import { useMemo } from "react";
import { type CampaignTrialRow } from "@/shared/lib/schemas";
import { useChartTheme, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

type CampaignPerformanceBarChartProps = {
  rows: CampaignTrialRow[];
  selectedTrialId: number | null;
  loading: boolean;
};

type ChartDatum = { trialId: number; label: string; value: number; selected: boolean };

function toData(rows: CampaignTrialRow[], selectedTrialId: number | null): ChartDatum[] {
  const items: ChartDatum[] = [];
  for (const row of rows) {
    const trialId = row.trial_id;
    const value = Number(row.baseline_mean_net_bps_all);
    if (trialId === null || trialId === undefined || !Number.isFinite(value)) continue;
    items.push({
      trialId: Number(trialId),
      label: `T${trialId}`,
      value,
      selected: selectedTrialId !== null && Number(trialId) === Number(selectedTrialId)
    });
  }
  return items.sort((a, b) => b.value - a.value).slice(0, 12);
}

// Mean Net (bps) comparison of the best 12 trials. Bar color is green/red by sign;
// the selected trial is outlined (identity is not color-only). Single axis.
function buildOption(data: ChartDatum[], theme: ChartTheme): EChartOption {
  return {
    grid: { left: 44, right: 16, top: 20, bottom: 28 },
    tooltip: {
      trigger: "item",
      formatter: (raw: unknown) => {
        const d = (raw as { data?: { info?: ChartDatum } }).data?.info;
        return d ? `${d.label} · mean_net ${d.value.toFixed(2)} bps` : "";
      }
    },
    xAxis: {
      type: "category",
      data: data.map((d) => d.label),
      axisLine: { lineStyle: { color: theme.axis } },
      axisTick: { show: false },
      axisLabel: { color: theme.textMuted }
    },
    yAxis: {
      type: "value",
      axisLabel: { color: theme.textMuted },
      splitLine: { lineStyle: { color: theme.grid } }
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 34,
        data: data.map((d) => ({
          value: d.value,
          info: d,
          itemStyle: {
            color: d.value >= 0 ? theme.up : theme.down,
            borderRadius: 4,
            borderColor: d.selected ? theme.text : "transparent",
            borderWidth: d.selected ? 2 : 0
          }
        })),
        label: {
          show: true,
          position: "top",
          color: theme.textMuted,
          formatter: (p: { value?: number }) => Number(p.value ?? 0).toFixed(1)
        }
      }
    ]
  };
}

export function CampaignPerformanceBarChart({ rows, selectedTrialId, loading }: CampaignPerformanceBarChartProps) {
  const theme = useChartTheme();
  const data = useMemo(() => toData(rows, selectedTrialId), [rows, selectedTrialId]);
  const option = useMemo(() => buildOption(data, theme), [data, theme]);
  if (loading) return <p className="muted">Loading model performance...</p>;
  if (data.length === 0) {
    return <p className="muted">No model performance values found for current campaign trial set.</p>;
  }
  return (
    <div className="campaign-performance-chart">
      <EChart option={option} height={280} />
      <p className="muted">Metric: Mean Net (bps), top 12 trials in current list.</p>
    </div>
  );
}
