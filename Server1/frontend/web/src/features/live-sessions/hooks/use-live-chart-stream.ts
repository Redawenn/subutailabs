import { useEffect, useRef, useState } from "react";
import { API_BASE } from "@/shared/lib/api";
import {
  liveChartCandleSchema,
  liveChartSnapshotSchema,
  type LiveChartCandle
} from "@/shared/lib/schemas-live";
import { createLiveChartSession, type AuthedFetch } from "../api/live-sessions-api";

type Params = {
  sessionId: string;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  enabled?: boolean;
};

// Maximum number of candles kept on screen (30 min of 1s). The chart only shows a live window.
const MAX_CANDLES = 1800;
// SSE backoff + circuit breaker (same philosophy as use-live-session-stream: never storm).
const BASE_DELAY_MS = 2000;
const MAX_DELAY_MS = 30000;
const BREAKER_THRESHOLD = 5;
const BREAKER_DELAY_MS = 60000;

function upsertCandle(prev: LiveChartCandle[], c: LiveChartCandle): LiveChartCandle[] {
  const n = prev.length;
  if (n > 0 && prev[n - 1].t === c.t) {
    const next = prev.slice();
    next[n - 1] = c;
    return next;
  }
  if (n > 0 && c.t < prev[n - 1].t) {
    // Rare: an out-of-order candle -> add + sort + dedupe (the last one wins).
    const map = new Map<number, LiveChartCandle>();
    for (const x of prev) map.set(x.t, x);
    map.set(c.t, c);
    const sorted = Array.from(map.values()).sort((a, b) => a.t - b.t);
    return sorted.length > MAX_CANDLES ? sorted.slice(-MAX_CANDLES) : sorted;
  }
  const next = [...prev, c];
  return next.length > MAX_CANDLES ? next.slice(-MAX_CANDLES) : next;
}

export function useLiveChartStream({ sessionId, authedFetch, isLoaded, isSignedIn, enabled = true }: Params) {
  const [candles, setCandles] = useState<LiveChartCandle[]>([]);
  const [connStatus, setConnStatus] = useState("connecting");

  const authedFetchRef = useRef(authedFetch);
  authedFetchRef.current = authedFetch;

  useEffect(() => {
    if (!enabled || !sessionId || !isLoaded || !isSignedIn) {
      return;
    }
    let eventSource: EventSource | null = null;
    let closed = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let failures = 0;

    const nextDelay = () => {
      if (failures >= BREAKER_THRESHOLD) return BREAKER_DELAY_MS;
      return Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** Math.max(0, failures - 1));
    };

    const teardown = () => {
      if (eventSource) {
        eventSource.removeEventListener("open", onOpen as EventListener);
        eventSource.removeEventListener("chart_snapshot", onSnapshot as EventListener);
        eventSource.removeEventListener("chart_candle", onCandle as EventListener);
        eventSource.removeEventListener("error", onErr as EventListener);
        eventSource.close();
        eventSource = null;
      }
    };

    const scheduleReconnect = () => {
      if (closed || reconnectTimer) return;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        void connect();
      }, nextDelay());
    };

    const onOpen = () => {
      failures = 0;
      setConnStatus("connected");
    };

    const onSnapshot = (raw: MessageEvent) => {
      try {
        const parsed = liveChartSnapshotSchema.safeParse(JSON.parse(raw.data));
        if (parsed.success) setCandles(parsed.data.candles.slice(-MAX_CANDLES));
      } catch {
        // no-op
      }
    };

    const onCandle = (raw: MessageEvent) => {
      try {
        const parsed = liveChartCandleSchema.safeParse(JSON.parse(raw.data));
        if (parsed.success) setCandles((prev) => upsertCandle(prev, parsed.data));
      } catch {
        // no-op
      }
    };

    const onErr = () => {
      failures += 1;
      setConnStatus("disconnected");
      teardown();
      scheduleReconnect();
    };

    const connect = async () => {
      if (closed) return;
      try {
        setConnStatus("connecting");
        await createLiveChartSession(authedFetchRef.current, sessionId);
      } catch {
        failures += 1;
        setConnStatus("disconnected");
        scheduleReconnect();
        return;
      }
      if (closed) return;
      const url = `${API_BASE}/api/v1/live-sessions/${sessionId}/chart/stream`;
      const es = new EventSource(url, { withCredentials: true });
      eventSource = es;
      es.addEventListener("open", onOpen as EventListener);
      es.addEventListener("chart_snapshot", onSnapshot as EventListener);
      es.addEventListener("chart_candle", onCandle as EventListener);
      es.addEventListener("error", onErr as EventListener);
    };

    void connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      teardown();
    };
  }, [enabled, isLoaded, isSignedIn, sessionId]);

  return { candles, connStatus };
}
