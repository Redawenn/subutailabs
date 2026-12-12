import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { TERMINAL_RUN_STATES } from "@/entities/run/status-utils";
import { entitlementMeSchema, type RunArtifact, type RunDetail, type RunEvent } from "@/shared/lib/schemas";
import { DEBUG_ARTIFACT_KEYS, SIGNALS_ARTIFACT_PRIORITY, TRADES_ARTIFACT_PRIORITY } from "../constants";
import {
  downloadAllRunArtifacts,
  downloadRunArtifact,
  exportRunTradesCsv,
  getArtifactPreview,
  getRunAnalytics,
  getRunDetail,
  getRunModelInsights,
  getRunPriceSeries,
  getRunTrades,
  type AuthedFetch,
  type AuthedFetchBlob
} from "../api/run-detail-api";
import {
  asNumber,
  asRecord,
  formatBpsPercent,
  formatFixed,
  formatInt,
  formatMinutes,
  formatQuote,
  formatRatioPercent,
  isPreviewableArtifact,
  mergeEvent
} from "../lib/run-detail-utils";

type UseRunDetailDataParams = {
  runId: string;
  authedFetch: AuthedFetch;
  authedFetchBlob: AuthedFetchBlob;
  isLoaded: boolean;
  isSignedIn: boolean;
};

type DetailedMetricGroup = { title: string; items: Array<{ label: string; value: string }> };

function readCapabilityBool(capabilities: Record<string, unknown> | null | undefined, key: string): boolean {
  const value = capabilities?.[key];
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value > 0;
  if (typeof value === "string") {
    const normalized = value.trim().toLowerCase();
    return normalized === "1" || normalized === "true" || normalized === "yes" || normalized === "on";
  }
  return false;
}

function pickPriorityArtifactKey(artifacts: RunArtifact[], keys: readonly string[]): string {
  for (const key of keys) {
    if (artifacts.some((artifact) => artifact.artifact_key === key)) return key;
  }
  return "";
}

export function useRunDetailData({
  runId,
  authedFetch,
  authedFetchBlob,
  isLoaded,
  isSignedIn
}: UseRunDetailDataParams) {
  const [selectedTrialId, setSelectedTrialId] = useState<number | null>(null);
  const [selectedArtifactKey, setSelectedArtifactKey] = useState("");
  const [selectedTradesArtifactKey, setSelectedTradesArtifactKey] = useState("");
  const [selectedSignalsArtifactKey, setSelectedSignalsArtifactKey] = useState("");
  const [liveTimeline, setLiveTimeline] = useState<RunEvent[]>([]);
  const [downloadingArtifactKey, setDownloadingArtifactKey] = useState("");
  const [tradesSearch, setTradesSearch] = useState("");
  const [tradesSide, setTradesSide] = useState<"all" | "long" | "short">("all");
  const [tradesEntryFrom, setTradesEntryFrom] = useState("");
  const [tradesEntryTo, setTradesEntryTo] = useState("");
  const [tradesPageIndex, setTradesPageIndex] = useState(0);
  const [tradesExporting, setTradesExporting] = useState(false);
  const [tradesExportError, setTradesExportError] = useState("");
  const [downloadingAllArtifacts, setDownloadingAllArtifacts] = useState(false);
  const lastEventIdRef = useRef(0);

  const detailQuery = useQuery({
    queryKey: ["run-detail", runId],
    queryFn: () => getRunDetail(authedFetch, runId),
    enabled: isLoaded && isSignedIn && Boolean(runId),
    refetchInterval: (query) =>
      TERMINAL_RUN_STATES.has(String((query.state.data as RunDetail | undefined)?.run?.status || "")) ? false : 8000
  });

  const analyticsQuery = useQuery({
    queryKey: ["run-analytics", runId, selectedTrialId],
    queryFn: () => getRunAnalytics(authedFetch, runId, selectedTrialId),
    enabled: isLoaded && isSignedIn && Boolean(runId),
    placeholderData: (prev) => prev,
    refetchInterval: () =>
      TERMINAL_RUN_STATES.has(String((detailQuery.data as RunDetail | undefined)?.run?.status || "")) ? false : 8000
  });

  const isCampaignRun = Boolean(detailQuery.data?.run?.optimizer_enabled)
    || Boolean(analyticsQuery.data?.campaign?.is_campaign);
  const campaignDefaultTrialId = analyticsQuery.data?.campaign?.selected_trial_id ?? analyticsQuery.data?.campaign?.active_trial?.trial_id ?? null;
  const effectiveTrialId = isCampaignRun ? (selectedTrialId ?? campaignDefaultTrialId ?? null) : null;
  const campaignActiveTrial = asRecord(analyticsQuery.data?.campaign?.active_trial);
  const campaignHasModelOutputs = Boolean(campaignActiveTrial.has_model_outputs);
  const campaignHasFullOutputs = Boolean(campaignActiveTrial.has_full_outputs);
  const campaignActiveTrialMessage = String(campaignActiveTrial.message || "");

  const modelInsightsQuery = useQuery({
    queryKey: ["run-model-insights", runId, effectiveTrialId],
    queryFn: () => getRunModelInsights(authedFetch, runId, effectiveTrialId),
    enabled: isLoaded && isSignedIn && Boolean(runId)
  });
  const entitlementQuery = useQuery({
    queryKey: ["entitlements", "me", "run-detail"],
    queryFn: () => authedFetch("/api/v1/entitlements/me", { schema: entitlementMeSchema }),
    enabled: isLoaded && isSignedIn
  });

  const mergedTimeline = useMemo(
    () => (liveTimeline || []).reduce((acc, event) => mergeEvent(acc, event), detailQuery.data?.timeline || []),
    [detailQuery.data?.timeline, liveTimeline]
  );
  const detail = useMemo(
    () => (detailQuery.data ? { ...detailQuery.data, timeline: mergedTimeline } : null),
    [detailQuery.data, mergedTimeline]
  );

  useEffect(() => {
    setLiveTimeline([]);
    lastEventIdRef.current = 0;
    setSelectedTrialId(null);
    setSelectedArtifactKey("");
    setSelectedTradesArtifactKey("");
    setSelectedSignalsArtifactKey("");
    setDownloadingArtifactKey("");
    setTradesSearch("");
    setTradesSide("all");
    setTradesEntryFrom("");
    setTradesEntryTo("");
    setTradesPageIndex(0);
    setTradesExporting(false);
    setTradesExportError("");
    setDownloadingAllArtifacts(false);
  }, [runId]);

  useEffect(() => {
    if (!isCampaignRun) return;
    if (selectedTrialId !== null && selectedTrialId !== undefined) return;
    if (campaignDefaultTrialId === null || campaignDefaultTrialId === undefined) return;
    setSelectedTrialId(campaignDefaultTrialId);
  }, [campaignDefaultTrialId, isCampaignRun, selectedTrialId]);

  useEffect(() => {
    const timeline = detailQuery.data?.timeline || [];
    if (timeline.length > 0) lastEventIdRef.current = Math.max(lastEventIdRef.current, timeline[timeline.length - 1].id);
  }, [detailQuery.data?.timeline]);

  const visibleArtifacts = useMemo(
    () => (detail?.artifacts || []).filter((artifact) => !DEBUG_ARTIFACT_KEYS.has(String(artifact.artifact_key || ""))),
    [detail?.artifacts]
  );
  const previewableArtifacts = useMemo(
    () => visibleArtifacts.filter((artifact) => isPreviewableArtifact(artifact)),
    [visibleArtifacts]
  );

  useEffect(() => {
    if (!detail || selectedArtifactKey) return;
    if (previewableArtifacts[0]) setSelectedArtifactKey(previewableArtifacts[0].artifact_key);
  }, [detail, previewableArtifacts, selectedArtifactKey]);

  useEffect(() => {
    if (selectedTradesArtifactKey) return;
    const preferred = pickPriorityArtifactKey(visibleArtifacts, TRADES_ARTIFACT_PRIORITY);
    if (preferred) setSelectedTradesArtifactKey(preferred);
  }, [selectedTradesArtifactKey, visibleArtifacts]);

  useEffect(() => {
    if (selectedSignalsArtifactKey) return;
    const preferred = pickPriorityArtifactKey(visibleArtifacts, SIGNALS_ARTIFACT_PRIORITY);
    if (preferred) setSelectedSignalsArtifactKey(preferred);
  }, [selectedSignalsArtifactKey, visibleArtifacts]);

  const previewQuery = useQuery({
    queryKey: ["artifact-preview", runId, selectedArtifactKey],
    queryFn: () => getArtifactPreview(authedFetch, runId, selectedArtifactKey),
    enabled: isLoaded && isSignedIn && Boolean(runId) && Boolean(selectedArtifactKey)
  });

  const tradesPreviewQuery = useQuery({
    queryKey: ["artifact-preview", runId, "trades", selectedTradesArtifactKey],
    queryFn: () => getArtifactPreview(authedFetch, runId, selectedTradesArtifactKey),
    enabled: isLoaded && isSignedIn && Boolean(runId) && Boolean(selectedTradesArtifactKey)
  });

  const signalsPreviewQuery = useQuery({
    queryKey: ["artifact-preview", runId, "signals", selectedSignalsArtifactKey, effectiveTrialId],
    queryFn: () => getArtifactPreview(authedFetch, runId, selectedSignalsArtifactKey, effectiveTrialId),
    enabled: isLoaded && isSignedIn && Boolean(runId) && Boolean(selectedSignalsArtifactKey)
  });

  const tradesLimit = 8;
  const tradesQuery = useQuery({
    queryKey: ["run-trades", runId, effectiveTrialId, tradesSearch, tradesSide, tradesEntryFrom, tradesEntryTo, tradesPageIndex],
    queryFn: () =>
      getRunTrades(authedFetch, runId, {
        q: tradesSearch,
        side: tradesSide,
        entry_from: tradesEntryFrom ? `${tradesEntryFrom}T00:00:00.000Z` : undefined,
        entry_to: tradesEntryTo ? `${tradesEntryTo}T23:59:59.999Z` : undefined,
        limit: tradesLimit,
        offset: tradesPageIndex * tradesLimit,
        trial_id: effectiveTrialId
      }),
    enabled: isLoaded && isSignedIn && Boolean(runId)
  });

  const priceSeriesQuery = useQuery({
    queryKey: ["run-price-series", runId, effectiveTrialId],
    queryFn: () => getRunPriceSeries(authedFetch, runId, effectiveTrialId),
    enabled: isLoaded && isSignedIn && Boolean(runId)
  });

  const results = asRecord(detail?.results);
  const analyticsMetrics = asRecord(analyticsQuery.data?.metrics);
  const analyticsBacktestSummary = asRecord(analyticsQuery.data?.backtest_summary);

  const modelSummary = isCampaignRun
    ? analyticsMetrics
    : (Object.keys(analyticsMetrics).length > 0 ? analyticsMetrics : asRecord(results.model_summary));
  const backtestSummary = isCampaignRun
    ? analyticsBacktestSummary
    : (Object.keys(analyticsBacktestSummary).length > 0
      ? analyticsBacktestSummary
      : asRecord(results.backtest_summary));
  const decisionSummary = isCampaignRun && !campaignHasFullOutputs ? {} : asRecord(results.decision_summary);
  const brokerSummary = isCampaignRun && !campaignHasFullOutputs ? {} : asRecord(results.broker_summary);
  const decisionBaseline = asRecord(modelSummary.decision_baseline);
  const overallMetrics = asRecord(modelSummary.overall_metrics);
  const quoteSymbol = String(detail?.run.symbol || "USDT").toUpperCase();

  // The headline return/drawdown KPIs come from the account (wallet) level; cumulative_net_bps /
  // max_drawdown_bps (sum of trade bps, ignores position size) would contradict the equity curve.
  const wallet = asRecord(backtestSummary.wallet);

  const metricEntries = [
    ["Net Return %", asNumber(wallet.total_return_pct) === null ? "-" : `${formatFixed(wallet.total_return_pct, 2)}%`],
    ["Max Drawdown %", asNumber(wallet.max_drawdown_pct) === null ? "-" : `${formatFixed(wallet.max_drawdown_pct, 2)}%`],
    ["Sharpe", formatFixed(backtestSummary.sharpe, 3)],
    ["Profit Factor", formatFixed(backtestSummary.profit_factor, 2)],
    ["OOF Hit Rate", formatRatioPercent(decisionBaseline.hit_rate, 2)],
    ["Trade Count", formatInt(backtestSummary.trade_count)]
  ] as const;

  const detailedMetricGroups: DetailedMetricGroup[] = [
    {
      title: "Performance",
      items: [
        { label: "Average Net Return", value: formatBpsPercent(backtestSummary.avg_net_bps) },
        { label: "Average Gross Return", value: formatBpsPercent(backtestSummary.avg_gross_bps) },
        { label: "Cumulative Net Return", value: formatBpsPercent(backtestSummary.cumulative_net_bps) },
        { label: "Max Drawdown", value: asNumber(wallet.max_drawdown_pct) === null ? "-" : `${formatFixed(wallet.max_drawdown_pct, 2)}%` },
        { label: "Sharpe", value: formatFixed(backtestSummary.sharpe, 3) },
        { label: "Sortino", value: formatFixed(backtestSummary.sortino, 3) },
        { label: "Calmar", value: formatFixed(backtestSummary.calmar, 3) },
        { label: "Exposure", value: asNumber(backtestSummary.exposure_pct) === null ? "-" : `${formatFixed(backtestSummary.exposure_pct, 2)}%` },
        { label: "Net PnL", value: formatQuote(backtestSummary.net_pnl_quote, quoteSymbol) },
        { label: "Gross PnL", value: formatQuote(backtestSummary.gross_pnl_quote, quoteSymbol) },
        { label: "Average Hold Time", value: formatMinutes(backtestSummary.avg_hold_minutes) }
      ]
    },
    {
      title: "Wallet",
      items: [
        { label: "Initial Balance", value: formatQuote(wallet.initial_balance, quoteSymbol) },
        { label: "Final Equity", value: formatQuote(wallet.final_equity, quoteSymbol) },
        { label: "Total Return", value: asNumber(wallet.total_return_pct) === null ? "-" : `${formatFixed(wallet.total_return_pct, 2)}%` },
        { label: "Peak Equity", value: formatQuote(wallet.peak_equity, quoteSymbol) },
        { label: "Max Drawdown", value: formatQuote(wallet.max_drawdown_quote, quoteSymbol) },
        { label: "Total Fees", value: formatQuote(wallet.total_fees_quote, quoteSymbol) },
        { label: "Leverage", value: asNumber(wallet.configured_leverage) === null ? "-" : `${formatFixed(wallet.configured_leverage, 2)}x` },
        { label: "Avg Exposure", value: asNumber(wallet.avg_exposure_pct) === null ? "-" : `${formatFixed(wallet.avg_exposure_pct, 1)}%` },
        { label: "Max Exposure", value: asNumber(wallet.max_exposure_pct) === null ? "-" : `${formatFixed(wallet.max_exposure_pct, 1)}%` },
        { label: "Ruin", value: String(Boolean(wallet.ruin)) }
      ]
    },
    {
      title: "Trade Quality",
      items: [
        { label: "Profit Factor", value: formatFixed(backtestSummary.profit_factor, 2) },
        { label: "Expectancy", value: formatBpsPercent(backtestSummary.expectancy_bps) },
        { label: "Payoff Ratio", value: formatFixed(backtestSummary.payoff_ratio, 2) },
        { label: "Average Win", value: formatBpsPercent(backtestSummary.avg_win_bps) },
        { label: "Average Loss", value: formatBpsPercent(backtestSummary.avg_loss_bps) },
        { label: "Best Trade", value: formatBpsPercent(backtestSummary.best_trade_bps) },
        { label: "Worst Trade", value: formatBpsPercent(backtestSummary.worst_trade_bps) },
        { label: "Max Drawdown (signal)", value: formatBpsPercent(backtestSummary.max_drawdown_bps) },
        { label: "Max Consecutive Wins", value: formatInt(backtestSummary.max_consecutive_wins) },
        { label: "Max Consecutive Losses", value: formatInt(backtestSummary.max_consecutive_losses) }
      ]
    },
    {
      title: "Model (OOF)",
      items: [
        { label: "MAE (bps)", value: formatFixed(overallMetrics.mae_bps, 3) },
        { label: "RMSE (bps)", value: formatFixed(overallMetrics.rmse_bps, 3) },
        { label: "Directional Accuracy", value: formatRatioPercent(overallMetrics.directional_accuracy, 2) },
        { label: "IC Spearman", value: formatFixed(overallMetrics.ic_spearman, 4) },
        { label: "OOF Coverage", value: formatRatioPercent(overallMetrics.oof_coverage, 2) }
      ]
    },
    {
      title: "Decision",
      items: [
        { label: "Buffer (bps)", value: formatFixed(asRecord(decisionBaseline.thresholds).buffer_bps, 3) },
        { label: "Min Edge Score", value: formatFixed(asRecord(decisionBaseline.thresholds).min_edge_score, 3) },
        { label: "Uncertainty Floor (bps)", value: formatFixed(asRecord(decisionBaseline.thresholds).unc_floor_bps, 3) },
        { label: "Trade Rate", value: formatRatioPercent(decisionBaseline.trade_rate, 2) },
        { label: "Trade Count", value: formatInt(decisionBaseline.trade_count) },
        { label: "Hit Rate", value: formatRatioPercent(decisionBaseline.hit_rate, 2) },
        { label: "Mean Net (All)", value: formatBpsPercent(decisionBaseline.mean_net_bps_all) },
        { label: "Mean Net (Trade)", value: formatBpsPercent(decisionBaseline.mean_net_bps_trade) },
        { label: "Gate Passed", value: String(Boolean(decisionBaseline.gate_passed)) }
      ]
    },
    {
      title: "Execution",
      items: [
        { label: "Decision Processed", value: formatInt(decisionSummary.processed_count) },
        { label: "Decision Published", value: formatInt(decisionSummary.published_count) },
        { label: "Decision Dropped", value: formatInt(decisionSummary.dropped_count) },
        { label: "Broker Processed", value: formatInt(brokerSummary.processed_count) },
        { label: "Broker Published", value: formatInt(brokerSummary.published_count) },
        { label: "Broker Dropped", value: formatInt(brokerSummary.dropped_count) },
        { label: "Guarded Count", value: formatInt(asRecord(backtestSummary.guard_counts).guarded_count) },
        { label: "Stale Guard", value: formatInt(asRecord(backtestSummary.guard_counts).stale_guard_count) },
        { label: "Missing Quote Guard", value: formatInt(asRecord(backtestSummary.guard_counts).missing_quote_count) }
      ]
    }
  ];

  const pushLiveEvent = useCallback((event: RunEvent) => {
    lastEventIdRef.current = Math.max(lastEventIdRef.current, event.id);
    setLiveTimeline((prev) => mergeEvent(prev, event));
  }, []);

  const downloadArtifact = useCallback(
    async (artifact: RunArtifact) => {
      if (!runId) return;
      setDownloadingArtifactKey(artifact.artifact_key);
      try {
        const blob = await downloadRunArtifact(authedFetchBlob, runId, artifact.artifact_key);
        const objectUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = artifact.filename || `${artifact.artifact_key}.bin`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(objectUrl);
      } finally {
        setDownloadingArtifactKey("");
      }
    },
    [authedFetchBlob, runId]
  );

  const downloadAllArtifacts = useCallback(async () => {
    if (!runId) return;
    setDownloadingAllArtifacts(true);
    try {
      const blob = await downloadAllRunArtifacts(authedFetchBlob, runId);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `artifacts_${runId}.zip`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } finally {
      setDownloadingAllArtifacts(false);
    }
  }, [authedFetchBlob, runId]);

  const canExportTradesCsv = useMemo(() => {
    if (isCampaignRun && !campaignHasFullOutputs) return false;
    const tradesArtifact = visibleArtifacts.find((item) => item.artifact_key === "paperbroker_trades_closed");
    return Boolean(tradesArtifact?.can_download);
  }, [campaignHasFullOutputs, isCampaignRun, visibleArtifacts]);

  const allowShapInsights = useMemo(
    () => readCapabilityBool((entitlementQuery.data?.capabilities || {}) as Record<string, unknown>, "allow_shap"),
    [entitlementQuery.data?.capabilities]
  );

  const exportTradesCsv = useCallback(async () => {
    if (!runId) return;
    setTradesExportError("");
    setTradesExporting(true);
    try {
      const blob = await exportRunTradesCsv(authedFetchBlob, runId, {
        q: tradesSearch,
        side: tradesSide,
        entry_from: tradesEntryFrom ? `${tradesEntryFrom}T00:00:00.000Z` : undefined,
        entry_to: tradesEntryTo ? `${tradesEntryTo}T23:59:59.999Z` : undefined,
        trial_id: effectiveTrialId
      });
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `run-${runId}-trades.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (error) {
      setTradesExportError(String(error));
    } finally {
      setTradesExporting(false);
    }
  }, [authedFetchBlob, effectiveTrialId, runId, tradesSearch, tradesSide, tradesEntryFrom, tradesEntryTo]);

  const runtimeDuration = useMemo(() => {
    const timeline = detail?.timeline || [];
    if (!timeline.length) return "-";
    const running = timeline.find((event) => String(event.status).toLowerCase() === "running");
    const completed = [...timeline].reverse().find((event) => String(event.status).toLowerCase() === "completed");
    if (!running || !completed) return "-";
    const startMs = Date.parse(String(running.created_at || ""));
    const endMs = Date.parse(String(completed.created_at || ""));
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs < startMs) return "-";
    const totalSec = Math.floor((endMs - startMs) / 1000);
    const hours = Math.floor(totalSec / 3600);
    const minutes = Math.floor((totalSec % 3600) / 60);
    const seconds = totalSec % 60;
    if (hours > 0) return `${hours}h ${minutes}m ${seconds}s`;
    if (minutes > 0) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
  }, [detail?.timeline]);

  return {
    detail,
    detailQuery,
    analyticsQuery,
    modelInsightsQuery,
    previewQuery,
    tradesPreviewQuery,
    signalsPreviewQuery,
    tradesQuery,
    selectedTrialId,
    setSelectedTrialId,
    selectedArtifactKey,
    setSelectedArtifactKey,
    selectedTradesArtifactKey,
    selectedSignalsArtifactKey,
    visibleArtifacts,
    previewableArtifacts,
    errorText: detailQuery.error ? String(detailQuery.error) : "",
    analyticsErrorText: analyticsQuery.error ? String(analyticsQuery.error) : "",
    modelInsightsErrorText: modelInsightsQuery.error ? String(modelInsightsQuery.error) : "",
    previewError: previewQuery.error ? String(previewQuery.error) : "",
    tradesPreviewError: tradesPreviewQuery.error ? String(tradesPreviewQuery.error) : "",
    signalsPreviewError: signalsPreviewQuery.error ? String(signalsPreviewQuery.error) : "",
    tradesError: tradesQuery.error ? String(tradesQuery.error) : tradesExportError,
    metricEntries,
    detailedMetricGroups,
    progressValue: asNumber(detail?.run.progress_pct) ?? 0,
    modelSummary,
    backtestSummary,
    decisionSummary,
    brokerSummary,
    decisionBaseline,
    overallMetrics,
    campaign: analyticsQuery.data?.campaign?.is_campaign
      ? analyticsQuery.data.campaign
      : (isCampaignRun ? { is_campaign: true, aggregate_metrics: {}, pareto: [] } : null),
    campaignHasModelOutputs,
    campaignHasFullOutputs,
    campaignActiveTrialMessage,
    modelInsights: modelInsightsQuery.data || null,
    allowShapInsights,
    equityCurve: analyticsQuery.data?.equity_curve || [],
    preview: previewQuery.data || null,
    tradesPreview: tradesPreviewQuery.data || null,
    signalsPreview: signalsPreviewQuery.data || null,
    lastEventIdRef,
    pushLiveEvent,
    downloadArtifact,
    downloadAllArtifacts,
    downloadingAllArtifacts,
    downloadingArtifactKey,
    runtimeDuration,
    tradesSearch,
    setTradesSearch,
    tradesSide,
    setTradesSide,
    tradesEntryFrom,
    setTradesEntryFrom,
    tradesEntryTo,
    setTradesEntryTo,
    tradesPageIndex,
    setTradesPageIndex,
    tradesLimit,
    tradesRows: tradesQuery.data?.rows || [],
    tradesTotal: tradesQuery.data?.total || 0,
    tradesShowingFrom: tradesQuery.data?.showing_from || 0,
    tradesShowingTo: tradesQuery.data?.showing_to || 0,
    canExportTradesCsv,
    exportTradesCsv,
    tradesExporting,
    priceSeriesQuery,
    priceSeries: priceSeriesQuery.data || null
  };
}
