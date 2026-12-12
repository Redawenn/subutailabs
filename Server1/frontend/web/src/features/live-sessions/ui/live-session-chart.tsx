"use client";

import { useCallback, useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts/core";
import { CandlestickChart, ScatterChart, BarChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AxisPointerComponent
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { Wifi, WifiOff } from "lucide-react";
import {
  type LiveChartCandle,
  type LiveSessionEvent,
  type LiveSessionTradeRow
} from "@/shared/lib/schemas-live";
import { Tabs } from "@/shared/ui/ds/tabs";
import { type AuthedFetch } from "../api/live-sessions-api";
import { useLiveChartController } from "../hooks/use-live-chart-controller";
import { snapToTf } from "../lib/chart-rollup";
import { CHART_TIMEFRAMES, isChartTimeframe } from "../lib/chart-timeframes";
import { buildMarkers, snapCategory } from "../lib/chart-markers";

echarts.use([
  CandlestickChart,
  ScatterChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AxisPointerComponent,
  CanvasRenderer
]);

type ChartInstance = ReturnType<typeof echarts.init>;
type ChartOption = Parameters<ChartInstance["setOption"]>[0];

type Props = {
  sessionId: string;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  active: boolean;
  trades: LiveSessionTradeRow[];
  timeline: LiveSessionEvent[];
  defaultTf: string;
};

const UP = "#16a34a";
const DOWN = "#dc2626";
const AXIS = "#8892a0";
// Number of candles visible on open / while following live (TradingView feel: candles at real
// width, the rest via scrolling). Following stops when the user scrolls back; the span is kept.
const VISIBLE_BARS = 90;
// Minimum y-axis half-range (as a fraction of the price). In a very narrow range (1s bid-ask jumps)
// the candles must NOT FILL the whole panel; the axis widens by itself when real movement happens.
const MIN_HALF_SPAN_FRAC = 0.0002;

function fmtTime(ms: number): string {
  const d = new Date(ms);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

// y min/max from the candles in the visible [s..e] window (min span + 15% padding). When the zoom
// changes, the y-axis fits the visible range (automatic scaling like TradingView).
function visibleYRange(candles: LiveChartCandle[], s: number, e: number): { min?: number; max?: number } {
  let lo = Infinity;
  let hi = -Infinity;
  const from = Math.max(0, s);
  const to = Math.min(candles.length - 1, e);
  for (let i = from; i <= to; i++) {
    if (candles[i].l < lo) lo = candles[i].l;
    if (candles[i].h > hi) hi = candles[i].h;
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return {};
  const mid = (lo + hi) / 2 || hi || 1;
  const half = Math.max((hi - lo) / 2, Math.abs(mid) * MIN_HALF_SPAN_FRAC);
  const pad = half * 0.15;
  return { min: mid - half - pad, max: mid + half + pad };
}

// Static config (built once). Data/window/y are merged on EVERY update; grid/style come from
// buildBaseOption -> zoom/pan are not reset. dataZoom: inside=wheel zoom + drag pan,
// slider=bottom scroll bar.
function buildBaseOption(): ChartOption {
  return {
    animation: false,
    grid: [
      { left: 56, right: 16, top: 12, height: "64%" },
      { left: 56, right: 16, top: "78%", height: "14%" }
    ],
    tooltip: { trigger: "axis", axisPointer: { type: "cross" } },
    axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
    xAxis: [
      { type: "category", data: [], gridIndex: 0, boundaryGap: true, axisLine: { lineStyle: { color: AXIS } }, axisLabel: { color: AXIS, hideOverlap: true } },
      { type: "category", data: [], gridIndex: 1, axisLine: { lineStyle: { color: AXIS } }, axisLabel: { show: false } }
    ],
    yAxis: [
      { scale: true, gridIndex: 0, splitLine: { lineStyle: { color: "rgba(136,146,160,0.15)" } }, axisLabel: { color: AXIS } },
      { scale: true, gridIndex: 1, splitNumber: 2, axisLabel: { color: AXIS }, splitLine: { show: false } }
    ],
    dataZoom: [
      { type: "inside", xAxisIndex: [0, 1], zoomOnMouseWheel: true, moveOnMouseMove: true, throttle: 50 },
      { type: "slider", xAxisIndex: [0, 1], height: 16, bottom: 2 }
    ],
    series: [
      { type: "candlestick", data: [], xAxisIndex: 0, yAxisIndex: 0, barMaxWidth: 24, itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN } },
      { type: "scatter", data: [], xAxisIndex: 0, yAxisIndex: 0, z: 10 },
      { type: "bar", data: [], xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 24 }
    ]
  };
}

export function LiveSessionChart({ sessionId, authedFetch, isLoaded, isSignedIn, active, trades, timeline, defaultTf }: Props) {
  const { candles, connStatus, tf, setTf, tfMs } = useLiveChartController({
    sessionId, authedFetch, isLoaded, isSignedIn, active, defaultTf
  });
  const elRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<ChartInstance | null>(null);
  const candlesRef = useRef<LiveChartCandle[]>([]);
  const followRef = useRef(true);                          // follow live data while at the right edge
  const spanRef = useRef(VISIBLE_BARS);                    // number of visible candles chosen by the user
  const winRef = useRef<{ s: number; e: number }>({ s: 0, e: 0 });

  const markers = useMemo(() => buildMarkers(trades, timeline), [trades, timeline]);

  // Apply the visible window (dataZoom) + the y-axis for the visible range. Called both when new
  // data arrives and when the user zooms/pans.
  const applyWindow = useCallback(() => {
    const chart = chartRef.current;
    const cands = candlesRef.current;
    const n = cands.length;
    if (!chart || n === 0) return;
    let s: number;
    let e: number;
    if (followRef.current) {
      e = n - 1;                                           // the right edge is always the last candle
      s = Math.max(0, n - spanRef.current);                // the span is kept (widens on zoom-out)
    } else {
      e = Math.min(winRef.current.e, n - 1);               // scrolled back: pin to the absolute index
      s = Math.max(0, Math.min(winRef.current.s, e > 0 ? e - 1 : 0));
    }
    winRef.current = { s, e };
    const y = visibleYRange(cands, s, e);
    chart.setOption(
      { dataZoom: [{ startValue: s, endValue: e }, { startValue: s, endValue: e }], yAxis: [{ min: y.min, max: y.max }, {}] },
      { lazyUpdate: true }
    );
  }, []);

  // Chart init + resize + zoom/pan listener (once). Window updates made with setOption do NOT
  // TRIGGER a 'dataZoom' event -> no feedback loop.
  useEffect(() => {
    if (!elRef.current) return;
    const chart = echarts.init(elRef.current, undefined, { renderer: "canvas" });
    chartRef.current = chart;
    chart.setOption(buildBaseOption());
    chart.on("dataZoom", () => {
      const n = candlesRef.current.length;
      if (n <= 1) return;
      const opt = chart.getOption() as { dataZoom?: Array<{ start?: number; end?: number }> };
      const startPct = opt.dataZoom?.[0]?.start ?? 0;
      const endPct = opt.dataZoom?.[0]?.end ?? 100;
      const s = Math.max(0, Math.round((startPct / 100) * (n - 1)));
      const e = Math.min(n - 1, Math.round((endPct / 100) * (n - 1)));
      winRef.current = { s, e };
      spanRef.current = Math.max(2, e - s + 1);
      followRef.current = endPct >= 99;                    // resume following when back at the right edge
      requestAnimationFrame(() => applyWindow());          // fit y to the new visible range
    });
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(elRef.current);
    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, [applyWindow]);

  // When the data changes, merge the candles/markers/volume, then apply the window + y.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    candlesRef.current = candles;
    const times = candles.map((c) => c.t);
    const categories = times.map((t) => fmtTime(t));
    const ohlc = candles.map((c: LiveChartCandle) => [c.o, c.c, c.l, c.h]);
    const volume = candles.map((c: LiveChartCandle) => ({
      value: c.v,
      itemStyle: { color: c.c >= c.o ? "rgba(22,163,74,0.4)" : "rgba(220,38,38,0.4)" }
    }));

    const markerData = markers
      .map((m) => {
        const cat = snapCategory(snapToTf(m.ts, tfMs), times);
        if (cat === null) return null;
        const catLabel = fmtTime(cat);
        if (m.kind === "entry") {
          return {
            value: [catLabel, m.price],
            symbol: "triangle",
            symbolRotate: m.side === "long" ? 0 : 180,
            symbolSize: 12,
            itemStyle: { color: m.side === "long" ? UP : DOWN }
          };
        }
        return {
          value: [catLabel, m.price],
          symbol: "circle",
          symbolSize: 9,
          itemStyle: { color: "#fff", borderColor: m.win ? UP : DOWN, borderWidth: 2 }
        };
      })
      .filter((d): d is NonNullable<typeof d> => d !== null);

    // Only data + categories are merged; grid/dataZoom type/style come from buildBaseOption.
    const dataOption: ChartOption = {
      xAxis: [{ data: categories }, { data: categories }],
      series: [{ data: ohlc }, { data: markerData }, { data: volume }]
    };
    chart.setOption(dataOption, { lazyUpdate: true });
    applyWindow();
  }, [candles, markers, tfMs, applyWindow]);

  const connected = connStatus === "connected";

  return (
    <div className="card">
      <div className="toolbar" style={{ marginBottom: 8 }}>
        <strong>Live Chart</strong>
        <Tabs
          tabs={[...CHART_TIMEFRAMES]}
          active={tf}
          onChange={(id) => { if (isChartTimeframe(id)) setTf(id); }}
          variant="pills"
        />
        <div style={{ flex: 1 }} />
        <span className={`badge badge--${connected ? "green" : "muted"}`}>
          {connected ? <Wifi size={13} /> : <WifiOff size={13} />} {connStatus}
        </span>
      </div>
      <div ref={elRef} style={{ width: "100%", height: 380 }} />
      {candles.length === 0 ? (
        <div className="muted" style={{ marginTop: 8 }}>
          Waiting for live candles… (fills within the first seconds while the session is active)
        </div>
      ) : null}
    </div>
  );
}
