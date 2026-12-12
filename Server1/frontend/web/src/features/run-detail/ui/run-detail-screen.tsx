"use client";

import { useCallback, useState } from "react";
import { useParams } from "next/navigation";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { formatBpsAsPct, formatDays, formatFixed, formatPercent, formatRatioPercent } from "../lib/run-detail-utils";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { EquityCurve } from "@/shared/ui/equity-curve";
import { LockedActionButton } from "@/shared/ui/entitlement-ui";
import { ArtifactsPanel } from "./artifacts-panel";
import { CampaignPanel } from "./campaign-panel";
import { CampaignPerformanceBarChart } from "./campaign-performance-bar-chart";
import { ModelInsightsPanel } from "./model-insights-panel";
import { PreviewPanel } from "./preview-panel";
import { ResultsPanel } from "./results-panel";
import { RunOverviewCard } from "./run-overview-card";
import { SignalsPanel } from "./signals-panel";
import { TimelinePanel } from "./timeline-panel";
import { TradesPriceChart } from "./trades-price-chart";
import { ReturnsHistogram } from "./returns-histogram";
import { DrawdownChart } from "./drawdown-chart";
import { useRunCampaignTrials } from "../hooks/use-run-campaign-trials";
import { useRunDetailData } from "../hooks/use-run-detail-data";
import { useRunEventsStream } from "../hooks/use-run-events-stream";

type TabKey = "overview" | "performance" | "trades" | "signals" | "model_insights" | "artifacts" | "logs";

function formatDateRange(start?: string | null, end?: string | null): string {
  if (!start || !end) return "-";
  const parse = (value: string) => {
    const parts = String(value).split(".");
    if (parts.length !== 3) return null;
    const [dd, mm, yyyy] = parts.map((x) => Number(x));
    if (!Number.isFinite(dd) || !Number.isFinite(mm) || !Number.isFinite(yyyy)) return null;
    return new Date(Date.UTC(yyyy, mm - 1, dd));
  };
  const s = parse(start);
  const e = parse(end);
  if (!s || !e || Number.isNaN(s.valueOf()) || Number.isNaN(e.valueOf())) return `${start} - ${end}`;
  const fmt = (d: Date) => d.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric", timeZone: "UTC" });
  return `${fmt(s)} - ${fmt(e)}`;
}

function formatSize(value?: number | null): string {
  if (value === null || value === undefined) return "-";
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return "-";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

function asNumberOrNull(value: unknown): number | null {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatCount(value: unknown): string {
  const n = asNumberOrNull(value);
  if (n === null) return "-";
  return Math.round(n).toString();
}

function formatMetric(value: unknown, digits = 2): string {
  const n = asNumberOrNull(value);
  if (n === null) return "-";
  return n.toFixed(digits);
}

function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "UTC",
    hour12: false
  });
}

export function RunDetailScreen() {
  const params = useParams<{ runId: string }>();
  const runId = Array.isArray(params?.runId) ? params.runId[0] : params?.runId || "";
  const { authedFetch, authedFetchBlob, isLoaded, isSignedIn } = useAuthedApi();
  const [tab, setTab] = useState<TabKey>("overview");
  const data = useRunDetailData({ runId, authedFetch, authedFetchBlob, isLoaded, isSignedIn });
  const campaignTrials = useRunCampaignTrials({
    authedFetch,
    runId,
    enabled: isLoaded && isSignedIn && Boolean(data.campaign?.is_campaign)
  });

  const getLastEventId = useCallback(() => data.lastEventIdRef.current, [data.lastEventIdRef]);
  const onStatusChange = useCallback((_status: string) => {}, []);
  useRunEventsStream({ runId, authedFetch, isLoaded, isSignedIn, getLastEventId, onEvent: data.pushLiveEvent, onStatusChange });

  if (data.errorText) {
    return <section className="app-page"><h2>Run Detail</h2><div className="card muted">{data.errorText}</div></section>;
  }
  if (!data.detail) {
    return <section className="app-page"><h2>Run Detail</h2>{!isLoaded ? <p className="muted">Auth loading...</p> : null}{isLoaded && !isSignedIn ? <p className="muted">Sign in required.</p> : null}{data.detailQuery.isLoading ? <p className="muted">Loading...</p> : null}</section>;
  }

  const run = data.detail.run;
  const isRuleBased = run.run_type === "rule_based";
  const timeframeMinutes = run.timeframe === "5m" ? 5 : run.timeframe === "10m" ? 10 : run.timeframe === "15m" ? 15 : run.timeframe === "30m" ? 30 : run.timeframe === "1h" ? 60 : run.timeframe === "4h" ? 240 : run.timeframe === "1d" ? 1440 : 5;
  const avgHoldBars = (() => {
    const bars = asNumberOrNull((data.backtestSummary as Record<string, unknown>).avg_hold_bars);
    if (bars !== null) return formatMetric(bars, 1);
    const mins = asNumberOrNull((data.backtestSummary as Record<string, unknown>).avg_hold_minutes);
    if (mins === null) return "-";
    return formatMetric(mins / timeframeMinutes, 1);
  })();
  // The headline return/drawdown KPIs come from the account (wallet) level; cumulative_net_bps
  // (sum of trade bps, ignores position size) contradicts the equity curve. See Max Drawdown (signal).
  const wallet = ((data.backtestSummary as Record<string, unknown>).wallet ?? {}) as Record<string, unknown>;
  const overviewMetricEntries = data.campaign?.is_campaign
    ? ([
      ["Requested Runs", formatCount(data.campaign.requested_runs)],
      ["Attempted Runs", formatCount(data.campaign.attempted_runs)],
      ["Successful Runs", formatCount(data.campaign.successful_runs)],
      ["Failed Runs", formatCount(data.campaign.failed_runs)],
      ["Gate Passed", formatCount(data.campaign.gate_passed_count)]
    ] as const)
    : data.metricEntries;
  return (
    <section className="app-page">
      <RunOverviewCard detail={data.detail} progressValue={data.progressValue} />
      {data.campaign?.is_campaign ? (
        <CampaignPanel
          campaign={data.campaign}
          rows={campaignTrials.rows}
          selectedTrialId={data.selectedTrialId}
          total={campaignTrials.total}
          pageIndex={campaignTrials.pageIndex}
          totalPages={campaignTrials.totalPages}
          canGoPrev={campaignTrials.canGoPrev}
          canGoNext={campaignTrials.canGoNext}
          searchQuery={campaignTrials.searchQuery}
          statusFilter={campaignTrials.statusFilter}
          gateFilter={campaignTrials.gateFilter}
          sort={campaignTrials.sort}
          loading={campaignTrials.query.isLoading}
          errorText={campaignTrials.query.error ? String(campaignTrials.query.error) : ""}
          onSearchQueryChange={campaignTrials.setSearchQuery}
          onStatusFilterChange={campaignTrials.setStatusFilter}
          onGateFilterChange={campaignTrials.setGateFilter}
          onSortChange={campaignTrials.setSort}
          onPrevPage={() => campaignTrials.setPageIndex(Math.max(0, campaignTrials.pageIndex - 1))}
          onNextPage={() => campaignTrials.setPageIndex(campaignTrials.pageIndex + 1)}
          onSelectTrialId={data.setSelectedTrialId}
        />
      ) : null}

      <div className="tabs">
        {(["overview", "performance", "trades", "signals", "model_insights", "artifacts", "logs"] as TabKey[]).map((item) => <button key={item} className={tab === item ? "is-active" : ""} type="button" onClick={() => setTab(item)}>{item === "model_insights" ? "Model Insights" : item}</button>)}
      </div>

      {tab === "overview" ? (
        <div className="kpi-grid">
          {overviewMetricEntries.map(([label, value]) => (
            <article key={label} className="kpi-card">
              <div>
                <span className="muted">{label}</span>
                <strong className="kpi-value">{value}</strong>
              </div>
            </article>
          ))}
        </div>
      ) : null}
      {tab === "overview" ? (
        <div className="run-detail-grid">
          <div className="dashboard-stack">
            {data.campaign?.is_campaign ? (
              <article className="card chart-card">
                <h3>Model Performance</h3>
                <CampaignPerformanceBarChart
                  rows={campaignTrials.rows}
                  selectedTrialId={data.selectedTrialId}
                  loading={campaignTrials.query.isLoading}
                />
              </article>
            ) : (
              <article className="card chart-card">
                <h3>Equity Curve</h3>
                <EquityCurve points={data.equityCurve} />
              </article>
            )}
            <article className="card">
              <div className="section-title-row">
                <h3>Recent Run Events</h3>
                <button type="button" className="button secondary" onClick={() => setTab("logs")}>View Full Log</button>
              </div>
              <table>
                <thead><tr><th>Status</th><th>Step</th><th>Message</th><th>Progress</th><th>Time</th></tr></thead>
                <tbody>
                  {[...data.detail.timeline].slice(-5).reverse().map((event) => (
                    <tr key={event.id}>
                      <td>{event.status}</td>
                      <td>{event.step || "-"}</td>
                      <td>{event.message}</td>
                      <td>{event.progress_pct ?? "-"}</td>
                      <td>{formatRelativeTime(event.created_at)} ago</td>
                    </tr>
                  ))}
                  {data.detail.timeline.length === 0 ? <tr><td colSpan={5} className="muted">No timeline events.</td></tr> : null}
                </tbody>
              </table>
            </article>
            <article className="card">
              <div className="section-title-row">
                <h3>Recent Artifacts</h3>
                <button type="button" className="button secondary" onClick={() => setTab("artifacts")}>View All Artifacts</button>
              </div>
              <table>
                <thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Updated</th><th>Download</th></tr></thead>
                <tbody>
                  {data.visibleArtifacts.slice(0, 4).map((artifact) => (
                    <tr key={`${artifact.artifact_key}-${artifact.created_at}`}>
                      <td>{artifact.filename}</td>
                      <td>{artifact.artifact_type}</td>
                      <td>{formatSize(artifact.size_bytes)}</td>
                      <td>{formatRelativeTime(artifact.created_at)} ago</td>
                      <td>
                        <button
                          type="button"
                          className="button secondary"
                          onClick={() => void data.downloadArtifact(artifact)}
                          disabled={data.downloadingArtifactKey === artifact.artifact_key || artifact.can_download === false}
                          title={artifact.can_download === false ? "Download is unavailable on your current plan." : ""}
                        >
                          {artifact.can_download === false ? "Locked" : data.downloadingArtifactKey === artifact.artifact_key ? "Downloading..." : "Download"}
                        </button>
                      </td>
                    </tr>
                  ))}
                  {data.visibleArtifacts.length === 0 ? <tr><td colSpan={5} className="muted">No artifacts.</td></tr> : null}
                </tbody>
              </table>
            </article>
          </div>
          <article className="card">
            <h3>Run Summary</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Dataset</span><strong>{run.dataset_name || run.dataset_id}</strong></div>
              <div className="summary-row"><span>Feature Set</span><strong>{run.feature_set_name || run.feature_set_id}</strong></div>
              {!isRuleBased ? <div className="summary-row"><span>Model</span><strong>{run.model_name || run.model_id || "-"}</strong></div> : null}
              {!isRuleBased ? <div className="summary-row"><span>Label Set</span><strong>{run.label_set_name || run.label_set_id || "-"}</strong></div> : null}
              {!isRuleBased ? <div className="summary-row"><span>Validation</span><strong>{run.validation_strategy || "-"}</strong></div> : null}
              {!isRuleBased ? (
                <div className="summary-row">
                  <span>Auto-Train</span>
                  <strong>{run.optimizer_enabled === undefined || run.optimizer_enabled === null ? "-" : run.optimizer_enabled ? "Enabled" : "Disabled"}</strong>
                </div>
              ) : null}
              {!isRuleBased ? (
                <div className="summary-row">
                  <span>SHAP</span>
                  <strong>{run.shap_enabled === undefined || run.shap_enabled === null ? "-" : run.shap_enabled ? "Enabled" : "Disabled"}</strong>
                </div>
              ) : null}
              {isRuleBased ? <div className="summary-row"><span>Strategy</span><strong>{run.strategy_name || run.strategy_id || "-"}</strong></div> : null}
              <div className="summary-row"><span>Train Window</span><strong>{formatDateRange(run.train_start_date, run.train_end_date)}</strong></div>
              <div className="summary-row"><span>Backtest Window</span><strong>{formatDateRange(run.backtest_start_date, run.backtest_end_date)}</strong></div>
              <div className="summary-row"><span>Broker Costs</span><strong>{`fee ${String((data.decisionSummary as Record<string, unknown>).fee_bps ?? "-")} bps, spread ${String((data.decisionSummary as Record<string, unknown>).spread_bps ?? "-")} bps, slippage ${String((data.decisionSummary as Record<string, unknown>).slippage_bps ?? "-")} bps`}</strong></div>
              <div className="summary-row"><span>Runtime</span><strong>{data.runtimeDuration}</strong></div>
            </div>
          </article>
        </div>
      ) : null}

      {tab === "performance" ? <div className="dashboard-stack">
        <div className="kpi-grid">
          <article className="kpi-card"><div><span className="muted">Net Return %</span><strong className="kpi-value">{formatPercent(wallet.total_return_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Max Drawdown %</span><strong className="kpi-value">{formatPercent(wallet.max_drawdown_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Profit Factor</span><strong className="kpi-value">{formatFixed((data.backtestSummary as Record<string, unknown>).profit_factor, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Sharpe</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).sharpe, 3)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Sortino</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).sortino, 3)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Calmar</span><strong className="kpi-value">{formatFixed((data.backtestSummary as Record<string, unknown>).calmar, 3)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">CAGR</span><strong className="kpi-value">{formatPercent((data.backtestSummary as Record<string, unknown>).cagr_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Ann. Volatility</span><strong className="kpi-value">{formatPercent((data.backtestSummary as Record<string, unknown>).ann_volatility_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Benchmark (B&amp;H)</span><strong className="kpi-value">{formatPercent((data.backtestSummary as Record<string, unknown>).benchmark_return_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Excess vs B&amp;H</span><strong className="kpi-value">{formatPercent((data.backtestSummary as Record<string, unknown>).excess_return_pct, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted">Trade Count</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).trade_count, 0)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted" title="Backtest: win percentage of closed trades (net profit > 0).">Win Rate</span><strong className="kpi-value">{`${formatMetric((data.backtestSummary as Record<string, unknown>).win_rate_pct, 2)}%`}</strong></div></article>
          <article className="kpi-card"><div><span className="muted" title="Model OOF decision baseline: share of opened trades whose realized net > 0 (out-of-fold).">Hit Rate</span><strong className="kpi-value">{formatRatioPercent((data.decisionBaseline as Record<string, unknown>).hit_rate, 2)}</strong></div></article>
          <article className="kpi-card"><div><span className="muted" title="Share of rows with a valid OOF prediction (data quality).">OOF Coverage</span><strong className="kpi-value">{formatRatioPercent((data.overallMetrics as Record<string, unknown>).oof_coverage, 2)}</strong></div></article>
        </div>
        {data.analyticsErrorText ? <div className="card muted">{data.analyticsErrorText}</div> : null}
        {data.campaign?.is_campaign && !data.campaignHasFullOutputs ? <div className="card muted">{data.campaignActiveTrialMessage || "Backtest and broker outputs are available only for selected model trial."}</div> : null}
        <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr 1fr", gap: 12 }}>
          <article className="card chart-card">
            <h3>Equity Curve</h3>
            {data.campaign?.is_campaign && !data.campaignHasFullOutputs ? (
              <p className="muted">{data.campaignActiveTrialMessage || "Equity curve is available only for selected model trial."}</p>
            ) : (
              <EquityCurve points={data.equityCurve} />
            )}
          </article>
          <article className="card">
            <h3>Performance Summary</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Avg Net (bps)</span><strong>{formatMetric((data.backtestSummary as Record<string, unknown>).avg_net_bps, 2)}</strong></div>
              <div className="summary-row"><span>Avg Gross (bps)</span><strong>{formatMetric((data.backtestSummary as Record<string, unknown>).avg_gross_bps, 2)}</strong></div>
              <div className="summary-row"><span>Avg Win (bps)</span><strong>{formatMetric((data.backtestSummary as Record<string, unknown>).avg_win_bps, 2)}</strong></div>
              <div className="summary-row"><span>Avg Loss (bps)</span><strong>{formatMetric((data.backtestSummary as Record<string, unknown>).avg_loss_bps, 2)}</strong></div>
              <div className="summary-row"><span>Payoff Ratio</span><strong>{formatFixed((data.backtestSummary as Record<string, unknown>).payoff_ratio, 2)}</strong></div>
              <div className="summary-row"><span>Avg Hold (bars)</span><strong>{avgHoldBars}</strong></div>
            </div>
          </article>
          <article className="card">
            <h3>Risk Metrics</h3>
            {(data.backtestSummary as Record<string, unknown>).risk_metrics_reliable === false ? (
              <p className="muted">⚠ Short backtest ({formatMetric((data.backtestSummary as Record<string, unknown>).risk_window_days, 1)} days) — annualized Sharpe/Vol/VaR are unreliable.</p>
            ) : null}
            <div className="summary-list">
              <div className="summary-row"><span>Max Drawdown</span><strong>{formatPercent(wallet.max_drawdown_pct, 2)}</strong></div>
              <div className="summary-row"><span>Max DD Duration</span><strong>{formatDays((data.backtestSummary as Record<string, unknown>).max_drawdown_duration_days, 0)}</strong></div>
              <div className="summary-row"><span>Time Underwater</span><strong>{formatPercent((data.backtestSummary as Record<string, unknown>).time_underwater_pct, 1)}</strong></div>
              <div className="summary-row"><span>Recovery</span><strong>{formatDays((data.backtestSummary as Record<string, unknown>).recovery_days, 0)}</strong></div>
              <div className="summary-row"><span>VaR 95%</span><strong>{`${formatMetric((data.backtestSummary as Record<string, unknown>).var_95_bps, 1)} bps`}</strong></div>
              <div className="summary-row"><span>CVaR 95%</span><strong>{`${formatMetric((data.backtestSummary as Record<string, unknown>).cvar_95_bps, 1)} bps`}</strong></div>
              <div className="summary-row"><span>Ann. Volatility</span><strong>{formatPercent((data.backtestSummary as Record<string, unknown>).ann_volatility_pct, 2)}</strong></div>
              <div className="summary-row"><span>Return Skew</span><strong>{formatFixed((data.backtestSummary as Record<string, unknown>).return_skew, 2)}</strong></div>
              <div className="summary-row"><span>Return Kurtosis</span><strong>{formatFixed((data.backtestSummary as Record<string, unknown>).return_kurtosis, 2)}</strong></div>
              <div className="summary-row"><span>Exposure</span><strong>{(() => { const e = (data.backtestSummary as Record<string, unknown>).exposure_pct; return e === null || e === undefined ? "-" : `${formatMetric(e, 2)}%`; })()}</strong></div>
            </div>
          </article>
        </div>
        <article className="card chart-card">
          <h3>Drawdown (Underwater)</h3>
          {data.campaign?.is_campaign && !data.campaignHasFullOutputs ? (
            <p className="muted">{data.campaignActiveTrialMessage || "Drawdown is available only for selected model trial."}</p>
          ) : (
            <DrawdownChart points={data.equityCurve} />
          )}
        </article>
        <article className="card">
          <h3>Robustness (Overfit / Significance)</h3>
          <p className="muted">PSR: the probability that the Sharpe is statistically above 0. Deflated Sharpe accounts for multiple-testing bias. Higher = more reliable.</p>
          {(data.backtestSummary as Record<string, unknown>).risk_metrics_reliable === false ? (
            <p className="muted">⚠ Short backtest ({formatMetric((data.backtestSummary as Record<string, unknown>).risk_window_days, 1)} days) — these values are not statistically reliable.</p>
          ) : null}
          <div className="kpi-grid">
            <article className="kpi-card"><div><span className="muted">PSR (Sharpe&gt;0)</span><strong className="kpi-value">{formatRatioPercent((data.backtestSummary as Record<string, unknown>).psr, 1)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Deflated Sharpe</span><strong className="kpi-value">{formatRatioPercent((data.backtestSummary as Record<string, unknown>).deflated_sharpe, 1)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Per-Period Sharpe</span><strong className="kpi-value">{formatFixed((data.backtestSummary as Record<string, unknown>).sharpe_periodic, 3)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Return Samples (n)</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).n_returns, 0)}</strong></div></article>
          </div>
        </article>
        <ResultsPanel
          backtestSummary={data.backtestSummary}
          decisionBaseline={data.decisionBaseline}
          detailedMetricGroups={data.detailedMetricGroups}
          tradesPreview={data.tradesPreview}
          tradesPreviewError={data.tradesPreviewError}
          tradesPreviewLoading={data.tradesPreviewQuery.isLoading}
          signalsPreview={data.signalsPreview}
          signalsPreviewError={data.signalsPreviewError}
          signalsPreviewLoading={data.signalsPreviewQuery.isLoading}
          selectedTradesArtifactKey={data.selectedTradesArtifactKey}
          selectedSignalsArtifactKey={data.selectedSignalsArtifactKey}
          subview="overview"
        />
      </div> : null}

      {tab === "trades" ? (
        <div className="dashboard-stack">
          {data.campaign?.is_campaign && !data.campaignHasFullOutputs ? (
            <div className="card muted">{data.campaignActiveTrialMessage || "Trades are available only for selected model trial."}</div>
          ) : null}
          <div className="kpi-grid">
            <article className="kpi-card"><div><span className="muted">Total Trades</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).trade_count, 0)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Long Trades</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).long_trades, 0)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Short Trades</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).short_trades, 0)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted" title="Backtest: win percentage of closed trades (net profit > 0).">Win Rate</span><strong className="kpi-value">{`${formatMetric((data.backtestSummary as Record<string, unknown>).win_rate_pct, 2)}%`}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Avg Net (bps)</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).avg_net_bps, 2)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Avg Hold (bars)</span><strong className="kpi-value">{avgHoldBars}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Best Trade</span><strong className="kpi-value">{formatBpsAsPct((data.backtestSummary as Record<string, unknown>).best_trade_bps, 2)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Worst Trade</span><strong className="kpi-value">{formatBpsAsPct((data.backtestSummary as Record<string, unknown>).worst_trade_bps, 2)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Max Consec. Wins</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).max_consecutive_wins, 0)}</strong></div></article>
            <article className="kpi-card"><div><span className="muted">Max Consec. Losses</span><strong className="kpi-value">{formatMetric((data.backtestSummary as Record<string, unknown>).max_consecutive_losses, 0)}</strong></div></article>
          </div>
          <article className="card chart-card">
            <h3>Price &amp; Trades</h3>
            <p className="muted">Note: fills are modeled from the last traded price; spread/slippage are not taken into account (optimistic fill assumption).</p>
            <TradesPriceChart
              points={data.priceSeries?.points || []}
              trades={data.priceSeries?.trades || []}
              loading={data.priceSeriesQuery.isLoading}
            />
          </article>
          <article className="card chart-card">
            <h3>Return Distribution</h3>
            <p className="muted">Net return (bps) distribution of closed trades; red = loss, green = profit, dashed line = 0 (break-even).</p>
            <ReturnsHistogram
              trades={data.priceSeries?.trades || []}
              loading={data.priceSeriesQuery.isLoading}
            />
          </article>
          <article className="card">
            <div className="section-title-row">
              <h3>Trades</h3>
              <LockedActionButton
                allowed={data.canExportTradesCsv}
                reason="Export requires Starter or higher."
                type="button"
                className="button secondary"
                disabled={data.tradesExporting}
                onClick={() => void data.exportTradesCsv()}
              >
                {data.tradesExporting ? "Exporting..." : "Export CSV"}
              </LockedActionButton>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1.6fr 0.8fr 1fr 1fr", gap: 10, marginTop: 12 }}>
              <input
                type="text"
                value={data.tradesSearch}
                placeholder="Search trade id"
                onChange={(event) => {
                  data.setTradesSearch(event.target.value);
                  data.setTradesPageIndex(0);
                }}
              />
              <select
                value={data.tradesSide}
                onChange={(event) => {
                  data.setTradesSide(event.target.value as "all" | "long" | "short");
                  data.setTradesPageIndex(0);
                }}
              >
                <option value="all">All sides</option>
                <option value="long">Long</option>
                <option value="short">Short</option>
              </select>
              <input
                type="date"
                value={data.tradesEntryFrom}
                onChange={(event) => {
                  data.setTradesEntryFrom(event.target.value);
                  data.setTradesPageIndex(0);
                }}
              />
              <input
                type="date"
                value={data.tradesEntryTo}
                onChange={(event) => {
                  data.setTradesEntryTo(event.target.value);
                  data.setTradesPageIndex(0);
                }}
              />
            </div>
            {data.tradesError ? <p className="muted" style={{ marginTop: 10 }}>{data.tradesError}</p> : null}
            <div className="table-wrap" style={{ marginTop: 12 }}>
              <table>
                <thead>
                  <tr>
                    <th>Trade ID</th>
                    <th>Entry Time</th>
                    <th>Exit Time</th>
                    <th>Side</th>
                    <th>Entry Price</th>
                    <th>Exit Price</th>
                    <th>Gross bps</th>
                    <th>Fee bps</th>
                    <th>Net bps</th>
                    <th>Hold (bars)</th>
                    <th>Status</th>
                    <th>Reason (open → close)</th>
                    <th>Spread bps</th>
                    <th>Slippage bps</th>
                  </tr>
                </thead>
                <tbody>
                  {data.tradesRows.map((row) => (
                    <tr key={`${row.trade_id}-${row.entry_ts}`}>
                      <td>{row.trade_id}</td>
                      <td>{formatDateTime(row.entry_ts)}</td>
                      <td>{formatDateTime(row.exit_ts)}</td>
                      <td>{row.side}</td>
                      <td>{formatMetric(row.entry_price, 4)}</td>
                      <td>{formatMetric(row.exit_price, 4)}</td>
                      <td>{formatMetric(row.gross_bps, 3)}</td>
                      <td>{formatMetric(row.fee_bps, 3)}</td>
                      <td style={{ color: row.net_bps > 0 ? "#15803d" : row.net_bps < 0 ? "#b91c1c" : "inherit" }}>
                        {formatMetric(row.net_bps, 3)}
                      </td>
                      <td>{row.hold_bars}</td>
                      <td style={{ color: row.status === "win" ? "#15803d" : row.status === "loss" ? "#b91c1c" : "inherit" }}>
                        {row.status}
                      </td>
                      <td className="muted">
                        {row.close_reason_code ? `${row.entry_reason_code ?? "?"} → ${row.close_reason_code}` : "—"}
                      </td>
                      <td>{row.spread_bps != null ? formatMetric(row.spread_bps, 3) : "—"}</td>
                      <td>{row.slippage_bps != null ? formatMetric(row.slippage_bps, 3) : "—"}</td>
                    </tr>
                  ))}
                  {data.tradesRows.length === 0 ? (
                    <tr><td colSpan={14} className="muted">No trades found.</td></tr>
                  ) : null}
                </tbody>
              </table>
            </div>
            <div className="section-title-row" style={{ marginTop: 12 }}>
              <span className="muted">Showing {data.tradesShowingFrom} to {data.tradesShowingTo} of {data.tradesTotal} trades</span>
              <div style={{ display: "inline-flex", gap: 8 }}>
                <button
                  type="button"
                  className="button secondary"
                  disabled={data.tradesPageIndex <= 0}
                  onClick={() => data.setTradesPageIndex(Math.max(0, data.tradesPageIndex - 1))}
                >
                  Prev
                </button>
                <button
                  type="button"
                  className="button secondary"
                  disabled={(data.tradesPageIndex + 1) * data.tradesLimit >= data.tradesTotal}
                  onClick={() => data.setTradesPageIndex(data.tradesPageIndex + 1)}
                >
                  Next
                </button>
              </div>
            </div>
          </article>
        </div>
      ) : null}

      {tab === "signals" ? <SignalsPanel
        signalsPreview={data.signalsPreview}
        signalsPreviewError={data.signalsPreviewError}
        signalsPreviewLoading={data.signalsPreviewQuery.isLoading}
        selectedSignalsArtifactKey={data.selectedSignalsArtifactKey}
      /> : null}
      {tab === "signals" && data.campaign?.is_campaign && !data.campaignHasModelOutputs ? (
        <div className="card muted" style={{ marginTop: 12 }}>
          {data.campaignActiveTrialMessage || "Signals are unavailable for this trial."}
        </div>
      ) : null}

      {tab === "model_insights" ? (
        <ModelInsightsPanel
          insights={data.modelInsights}
          overallMetrics={data.overallMetrics}
          loading={data.modelInsightsQuery.isLoading}
          errorText={data.modelInsightsErrorText}
          allowShapInsights={data.allowShapInsights}
        />
      ) : null}

      {tab === "artifacts" ? <div className="dashboard-stack">
                <ArtifactsPanel
                  artifacts={data.visibleArtifacts}
                  onDownload={data.downloadArtifact}
                  onDownloadAll={data.downloadAllArtifacts}
                  downloadingArtifactKey={data.downloadingArtifactKey}
                  downloadingAll={data.downloadingAllArtifacts}
                  downloadAllLockedReason="Artifact export requires Starter or higher."
                />
        <PreviewPanel previewableArtifacts={data.previewableArtifacts} selectedArtifactKey={data.selectedArtifactKey} onSelectedArtifactKeyChange={data.setSelectedArtifactKey} isLoading={data.previewQuery.isLoading} previewError={data.previewError} preview={data.preview} />
      </div> : null}

      {tab === "logs" ? <TimelinePanel timeline={data.detail.timeline} runtimeDuration={data.runtimeDuration} runId={run.run_id} /> : null}
    </section>
  );
}
