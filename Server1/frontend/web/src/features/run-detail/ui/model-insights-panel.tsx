import { type RunModelInsights } from "@/shared/lib/schemas";
import { LockedTableState, LockedValue } from "@/shared/ui/entitlement-ui";
import { formatRatioPercent } from "../lib/run-detail-utils";

type ModelInsightsPanelProps = {
  insights: RunModelInsights | null;
  overallMetrics: Record<string, unknown>;
  loading: boolean;
  errorText: string;
  allowShapInsights: boolean;
};

function formatNum(value: unknown, digits = 2): string {
  const num = Number(value);
  if (!Number.isFinite(num)) return "-";
  return num.toFixed(digits);
}

function maxAbsShap(rows: Array<{ mean_abs_shap?: number | null }>): number {
  return rows.reduce((acc, row) => {
    const value = Math.abs(Number(row.mean_abs_shap));
    return Number.isFinite(value) && value > acc ? value : acc;
  }, 0);
}

function DirectionCell({ corr }: { corr?: number | null }) {
  const num = Number(corr);
  if (!Number.isFinite(num)) return <span className="muted" title="No direction data">·</span>;
  const arrow = num > 0.05 ? "↑" : num < -0.05 ? "↓" : "→";
  const color = num > 0.05 ? "#16a34a" : num < -0.05 ? "#dc2626" : "#64748b";
  const title = `Feature↑ ${num > 0 ? "increases the prediction" : num < 0 ? "decreases the prediction" : "unclear effect"} (corr ${num.toFixed(2)})`;
  return <span style={{ color, fontWeight: 700 }} title={title}>{arrow}</span>;
}

function ShapBar({ value, max }: { value: unknown; max: number }) {
  const num = Number(value);
  if (!Number.isFinite(num)) return <>-</>;
  const pct = max > 0 ? Math.min(100, (Math.abs(num) / max) * 100) : 0;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
      <div style={{ flex: 1, height: 8, background: "rgba(148,163,184,0.18)", borderRadius: 4, overflow: "hidden" }}>
        <div style={{ width: `${pct}%`, height: "100%", background: "rgba(59,130,246,0.7)" }} />
      </div>
      <span style={{ minWidth: 56, textAlign: "right" }}>{num.toFixed(4)}</span>
    </div>
  );
}

export function ModelInsightsPanel({ insights, overallMetrics, loading, errorText, allowShapInsights }: ModelInsightsPanelProps) {
  if (loading) return <div className="card muted">Loading model insights...</div>;
  if (errorText) return <div className="card muted">{errorText}</div>;
  if (!insights) return <div className="card muted">Model insights unavailable.</div>;

  const shap = insights.shap;
  const validation = insights.validation;
  const flags = insights.quality_flags;
  const kpis = insights.kpis;
  const foldRows = validation.fold_metrics || [];
  const retTop = shap.ret_top_features || [];
  const uncTop = shap.unc_top_features || [];
  const retMax = maxAbsShap(retTop);
  const uncMax = maxAbsShap(uncTop);
  const retQuantiles = (shap.distribution as Record<string, unknown>).ret_abs_quantiles as Record<string, unknown> | undefined;
  const uncQuantiles = (shap.distribution as Record<string, unknown>).unc_abs_quantiles as Record<string, unknown> | undefined;
  const shapLockedReason = "Available on Pro plan.";

  const trainMetrics = (overallMetrics.train_metrics ?? {}) as Record<string, unknown>;
  const gapMetrics = (overallMetrics.oof_vs_train_gap ?? {}) as Record<string, unknown>;
  const hasTrainGap = Object.values(trainMetrics).some((v) => v !== null && v !== undefined);
  const overfitRows: Array<{ label: string; train: string; oof: string; gap: string }> = [
    { label: "MAE (bps)", train: formatNum(trainMetrics.mae_bps, 2), oof: formatNum(overallMetrics.mae_bps, 2), gap: formatNum(gapMetrics.mae_bps, 2) },
    { label: "RMSE (bps)", train: formatNum(trainMetrics.rmse_bps, 2), oof: formatNum(overallMetrics.rmse_bps, 2), gap: formatNum(gapMetrics.rmse_bps, 2) },
    { label: "Directional Acc", train: formatRatioPercent(trainMetrics.directional_accuracy, 1), oof: formatRatioPercent(overallMetrics.directional_accuracy, 1), gap: formatRatioPercent(gapMetrics.directional_accuracy, 1) },
    { label: "IC Spearman", train: formatNum(trainMetrics.ic_spearman, 4), oof: formatNum(overallMetrics.ic_spearman, 4), gap: formatNum(gapMetrics.ic_spearman, 4) }
  ];

  return (
    <div className="dashboard-stack">
      <div className="kpi-grid">
        <article className="kpi-card"><div><span className="muted">MAE (bps)</span><strong className="kpi-value">{formatNum(overallMetrics.mae_bps, 2)}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">RMSE (bps)</span><strong className="kpi-value">{formatNum(overallMetrics.rmse_bps, 2)}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Directional Accuracy</span><strong className="kpi-value">{formatRatioPercent(overallMetrics.directional_accuracy, 2)}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">IC Spearman</span><strong className="kpi-value">{formatNum(overallMetrics.ic_spearman, 4)}</strong></div></article>
        <article className="kpi-card"><div><span className="muted" title="IC Information Ratio = mean(fold IC) / std(fold IC). Higher = a more consistent signal across folds.">ICIR</span><strong className="kpi-value">{formatNum(kpis.icir, 3)}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Fold Count</span><strong className="kpi-value">{kpis.fold_count ?? "-"}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">OOF Coverage</span><strong className="kpi-value">{formatNum(kpis.oof_coverage_pct, 2)}%</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Rows Used</span><strong className="kpi-value">{kpis.rows_used ?? "-"}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">SHAP Ret Rows</span><strong className="kpi-value"><LockedValue allowed={allowShapInsights} value={kpis.shap_ret_rows ?? "-"} reason={shapLockedReason} /></strong></div></article>
        <article className="kpi-card"><div><span className="muted">SHAP Unc Rows</span><strong className="kpi-value"><LockedValue allowed={allowShapInsights} value={kpis.shap_unc_rows ?? "-"} reason={shapLockedReason} /></strong></div></article>
        <article className="kpi-card"><div><span className="muted">SHAP Recon MAE</span><strong className="kpi-value"><LockedValue allowed={allowShapInsights} value={formatNum(kpis.shap_reconstruction_mae_ret, 4)} reason={shapLockedReason} /></strong></div></article>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 12 }}>
        <div className="dashboard-stack">
          <article className="card">
            <h3>Train vs OOF (Overfit Check)</h3>
            <p className="muted">A large gap between train and OOF is a sign of overfitting (positive gap = OOF is worse / the model memorized).</p>
            {hasTrainGap ? (
              <table>
                <thead><tr><th>Metric</th><th>Train</th><th>OOF</th><th>Gap</th></tr></thead>
                <tbody>
                  {overfitRows.map((row) => (
                    <tr key={row.label}>
                      <td>{row.label}</td>
                      <td>{row.train}</td>
                      <td>{row.oof}</td>
                      <td>{row.gap}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No train vs OOF data (this metric is only produced for new runs).</p>
            )}
          </article>

          <article className="card">
            <h3>SHAP Status</h3>
            <p className="muted">{allowShapInsights ? (shap.message || "-") : "Visible, but locked on your current plan."}</p>
            <div className="summary-list">
              <div className="summary-row"><span>Enabled</span><strong><LockedValue allowed={allowShapInsights} value={shap.enabled ? "Yes" : "No"} reason={shapLockedReason} /></strong></div>
              <div className="summary-row"><span>Available</span><strong><LockedValue allowed={allowShapInsights} value={shap.available ? "Yes" : "No"} reason={shapLockedReason} /></strong></div>
              <div className="summary-row"><span>Validation Strategy</span><strong>{validation.strategy || "-"}</strong></div>
            </div>
          </article>

          <article className="card">
            <h3>SHAP Global Importance</h3>
            {!allowShapInsights ? <p className="muted">{shapLockedReason}</p> : null}
            {allowShapInsights && !shap.enabled ? <p className="muted">SHAP disabled for this run.</p> : null}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <div>
                <h4>Return (Top)</h4>
                <table>
                  <thead><tr><th>Feature</th><th>Mean |SHAP|</th><th title="Whether the feature value pushes the prediction up (↑) or down (↓)">Dir</th></tr></thead>
                  <tbody>
                    <LockedTableState allowed={allowShapInsights} colSpan={3} reason={shapLockedReason} />
                    {allowShapInsights ? retTop.slice(0, 10).map((row) => <tr key={`ret-${row.feature}`}><td>{row.feature}</td><td><ShapBar value={row.mean_abs_shap} max={retMax} /></td><td><DirectionCell corr={row.direction_corr} /></td></tr>) : null}
                    {allowShapInsights && retTop.length === 0 ? <tr><td colSpan={3} className="muted">No data</td></tr> : null}
                  </tbody>
                </table>
              </div>
              <div>
                <h4>Uncertainty (Top)</h4>
                <table>
                  <thead><tr><th>Feature</th><th>Mean |SHAP|</th><th title="Whether the feature value pushes the uncertainty up (↑) or down (↓)">Dir</th></tr></thead>
                  <tbody>
                    <LockedTableState allowed={allowShapInsights} colSpan={3} reason={shapLockedReason} />
                    {allowShapInsights ? uncTop.slice(0, 10).map((row) => <tr key={`unc-${row.feature}`}><td>{row.feature}</td><td><ShapBar value={row.mean_abs_shap} max={uncMax} /></td><td><DirectionCell corr={row.direction_corr} /></td></tr>) : null}
                    {allowShapInsights && uncTop.length === 0 ? <tr><td colSpan={3} className="muted">No data</td></tr> : null}
                  </tbody>
                </table>
              </div>
            </div>
          </article>

          <article className="card">
            <h3>SHAP Distribution</h3>
            <table>
              <thead><tr><th>Quantile</th><th>Return</th><th>Uncertainty</th></tr></thead>
              <tbody>
                <LockedTableState allowed={allowShapInsights} colSpan={3} reason={shapLockedReason} />
                {allowShapInsights ? ["q50", "q75", "q90", "q95", "q99"].map((q) => (
                  <tr key={q}>
                    <td>{q.toUpperCase()}</td>
                    <td>{formatNum(retQuantiles?.[q], 4)}</td>
                    <td>{formatNum(uncQuantiles?.[q], 4)}</td>
                  </tr>
                )) : null}
              </tbody>
            </table>
          </article>
        </div>

        <div className="dashboard-stack">
          <article className="card">
            <h3>Validation Splits</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Strategy</span><strong>{validation.strategy || "-"}</strong></div>
              <div className="summary-row"><span>Fold Count</span><strong>{validation.fold_count ?? "-"}</strong></div>
              <div className="summary-row"><span>Rows Input</span><strong>{String(validation.coverage?.rows_input ?? "-")}</strong></div>
              <div className="summary-row"><span>Rows Used</span><strong>{String(validation.coverage?.rows_used ?? "-")}</strong></div>
              <div className="summary-row"><span>Rows After Date</span><strong>{String(validation.coverage?.rows_after_date_filter ?? "-")}</strong></div>
            </div>
            <div className="table-wrap" style={{ marginTop: 10 }}>
              <table>
                <thead><tr><th>Fold</th><th>Rows</th><th>MAE</th><th>RMSE</th><th>IC</th><th>Dir Acc</th><th>Mean Net</th></tr></thead>
                <tbody>
                  {foldRows.map((row, idx) => (
                    <tr key={`fold-${idx}`}>
                      <td>{String(row.fold ?? idx + 1)}</td>
                      <td>{String(row.rows ?? row.val_size ?? "-")}</td>
                      <td>{formatNum(row.mae_bps, 2)}</td>
                      <td>{formatNum(row.rmse_bps, 2)}</td>
                      <td>{formatNum(row.ic_spearman, 4)}</td>
                      <td>{formatRatioPercent(row.directional_accuracy, 1)}</td>
                      <td>{formatNum(row.mean_net_bps_all, 3)}</td>
                    </tr>
                  ))}
                  {foldRows.length === 0 ? <tr><td colSpan={7} className="muted">Fold metrics unavailable.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </article>

          <article className="card">
            <h3>Quality Flags</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Selection Passed</span><strong>{flags.selection_passed === null || flags.selection_passed === undefined ? "-" : String(flags.selection_passed)}</strong></div>
              <div className="summary-row"><span>Gate Passed</span><strong>{flags.gate_passed === null || flags.gate_passed === undefined ? "-" : String(flags.gate_passed)}</strong></div>
            </div>
            <h4 style={{ marginTop: 10 }}>Gate Fail Reasons</h4>
            {flags.gate_fail_reasons.length === 0 ? <p className="muted">No gate fail reasons.</p> : (
              <ul>
                {flags.gate_fail_reasons.map((item) => <li key={item}>{item}</li>)}
              </ul>
            )}
          </article>
        </div>
      </div>
    </div>
  );
}
