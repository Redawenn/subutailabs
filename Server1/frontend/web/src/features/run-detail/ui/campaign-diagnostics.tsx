"use client";

import { useMemo } from "react";
import { asRecord } from "../lib/run-detail-utils";
import { useChartTheme, withAlpha, type ChartTheme } from "@/shared/lib/chart-theme";
import { EChart, type EChartOption } from "@/shared/ui/echart";

type CampaignDiagnosticsProps = {
  aggregateMetrics: Record<string, unknown>;
};

type HistoryPoint = { best_so_far?: number; value?: number };
type ImportanceRow = { param: string; value: number };

function toNumber(value: unknown): number | null {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

// Hyperparameter importance: horizontal bars (highest on top). Single series, accent hue.
function importanceOption(rows: ImportanceRow[], theme: ChartTheme): EChartOption {
  return {
    grid: { left: 8, right: 52, top: 8, bottom: 8, containLabel: true },
    tooltip: {
      trigger: "item",
      formatter: (raw: unknown) => {
        const p = raw as { name?: string; value?: number };
        return `${p.name}: ${(Number(p.value ?? 0) * 100).toFixed(1)}%`;
      }
    },
    xAxis: { type: "value", axisLabel: { show: false }, splitLine: { show: false }, axisLine: { show: false } },
    yAxis: {
      type: "category",
      inverse: true,
      data: rows.map((r) => r.param),
      axisTick: { show: false },
      axisLine: { lineStyle: { color: theme.axis } },
      axisLabel: { color: theme.textMuted }
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 16,
        data: rows.map((r) => r.value),
        itemStyle: { color: theme.accent, borderRadius: [0, 4, 4, 0] },
        label: {
          show: true,
          position: "right",
          color: theme.textMuted,
          formatter: (p: { value?: number }) => `${(Number(p.value ?? 0) * 100).toFixed(1)}%`
        }
      }
    ]
  };
}

// Convergence (best-so-far) line. Single series, light fill.
function convergenceOption(series: number[], theme: ChartTheme): EChartOption {
  return {
    grid: { left: 44, right: 12, top: 10, bottom: 18 },
    tooltip: { trigger: "axis", valueFormatter: (v: unknown) => Number(v).toFixed(3) },
    xAxis: {
      type: "category",
      data: series.map((_, i) => String(i)),
      boundaryGap: false,
      axisTick: { show: false },
      axisLine: { lineStyle: { color: theme.axis } },
      axisLabel: { show: false }
    },
    yAxis: { type: "value", scale: true, axisLabel: { color: theme.textMuted }, splitLine: { lineStyle: { color: theme.grid } } },
    series: [
      {
        type: "line",
        data: series,
        showSymbol: false,
        lineStyle: { width: 2, color: theme.up },
        itemStyle: { color: theme.up },
        areaStyle: { color: withAlpha(theme.up, 0.1) }
      }
    ]
  };
}

// Optuna transparency: objective names, hyperparameter importance (primary objective), convergence.
export function CampaignDiagnostics({ aggregateMetrics }: CampaignDiagnosticsProps) {
  const theme = useChartTheme();
  const objectiveNames = Array.isArray(aggregateMetrics.objective_names)
    ? (aggregateMetrics.objective_names as unknown[]).map((x) => String(x))
    : [];
  const primaryObjective = objectiveNames[0] || "mean_net_bps_all";
  const paramImportance = asRecord(aggregateMetrics.param_importance);
  const history = Array.isArray(aggregateMetrics.optimization_history)
    ? (aggregateMetrics.optimization_history as HistoryPoint[])
    : [];

  const importanceRows = useMemo<ImportanceRow[]>(() => {
    const primary = asRecord(paramImportance[primaryObjective]);
    return Object.entries(primary)
      .map(([param, value]) => ({ param, value: toNumber(value) ?? 0 }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 8);
  }, [paramImportance, primaryObjective]);

  const bestSeries = useMemo(
    () => history.map((h) => toNumber(h.best_so_far)).filter((v): v is number => v !== null),
    [history]
  );

  const impOption = useMemo(() => importanceOption(importanceRows, theme), [importanceRows, theme]);
  const convOption = useMemo(() => convergenceOption(bestSeries, theme), [bestSeries, theme]);

  if (objectiveNames.length === 0 && importanceRows.length === 0 && bestSeries.length === 0) {
    return <p className="muted">No optimization diagnostics (only produced for new campaign runs).</p>;
  }

  return (
    <div className="campaign-diagnostics">
      {objectiveNames.length > 0 ? <p className="muted">Objectives (maximize): {objectiveNames.join(" · ")}</p> : null}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginTop: 8 }}>
        <div>
          <h4>Hyperparameter Importance <span className="muted">({primaryObjective})</span></h4>
          {importanceRows.length === 0 ? (
            <p className="muted">No importance data.</p>
          ) : (
            <EChart option={impOption} height={Math.max(140, importanceRows.length * 28)} />
          )}
        </div>
        <div>
          <h4>Convergence <span className="muted">(best {primaryObjective})</span></h4>
          {bestSeries.length < 2 ? (
            <p className="muted">Not enough trials for convergence.</p>
          ) : (
            <EChart option={convOption} height={160} />
          )}
        </div>
      </div>
    </div>
  );
}
