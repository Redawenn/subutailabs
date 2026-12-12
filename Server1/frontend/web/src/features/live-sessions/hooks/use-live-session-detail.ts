import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getLiveSessionDetail,
  pauseLiveSession,
  resumeLiveSession,
  stopLiveSession,
  type AuthedFetch
} from "../api/live-sessions-api";
import { type LiveSessionEvent } from "@/shared/lib/schemas-live";
import { useLiveSessionStream } from "./use-live-session-stream";

type Params = { sessionId: string; authedFetch: AuthedFetch; isLoaded: boolean; isSignedIn: boolean };

type StreamEvent = LiveSessionEvent & { id?: number };

// SSE = INSTANT PRIMARY. These events arrive often and are applied directly to state (NO refetch);
// timeline/equity/last bar update instantly. The remaining (rare) events change status/trades/results
// -> they trigger polling with a light invalidate.
const HIGH_FREQ_EVENTS = new Set(["bar_processed", "equity_snapshot"]);

// Polling = SAFETY NET (reconcile). The instant stream comes from SSE; polling runs slowly only to
// recover missed events / SSE drops / reconnect gaps from the DB (authoritative).
const RECONCILE_POLL_MS = 12000;

export function useLiveSessionDetail({ sessionId, authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const [connStatus, setConnStatus] = useState("connecting");
  // The newest events received via SSE that polling has not caught yet (instant queue).
  const [sseTail, setSseTail] = useState<StreamEvent[]>([]);
  const lastEventIdRef = useRef(0);

  const detailQuery = useQuery({
    queryKey: ["live-session", sessionId],
    queryFn: () => getLiveSessionDetail(authedFetch, sessionId),
    enabled: isLoaded && isSignedIn && Boolean(sessionId),
    refetchInterval: RECONCILE_POLL_MS
  });

  const getLastEventId = useCallback(() => lastEventIdRef.current, []);

  const onEvent = useCallback(
    (event: StreamEvent) => {
      if (typeof event.id === "number") {
        lastEventIdRef.current = Math.max(lastEventIdRef.current, event.id);
      }
      // INSTANT: add the event to the queue (deduped by event_sequence). Since the timeline/KPIs are
      // derived from it, the screen updates the moment the event arrives without waiting for a refetch.
      setSseTail((prev) =>
        prev.some((e) => e.event_sequence === event.event_sequence) ? prev : [...prev, event]
      );
      // Rare events (trade/status/result) carry a DB row/status change -> light refresh.
      // Frequent events (bar/equity) come entirely from state, NO refetch.
      if (!HIGH_FREQ_EVENTS.has(event.type)) {
        void queryClient.invalidateQueries({ queryKey: ["live-session", sessionId] });
      }
    },
    [queryClient, sessionId]
  );

  useLiveSessionStream({
    sessionId,
    authedFetch,
    isLoaded,
    isSignedIn,
    getLastEventId,
    onEvent,
    onStatusChange: setConnStatus
  });

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: ["live-session", sessionId] });
    await queryClient.invalidateQueries({ queryKey: ["live-sessions"] });
  };

  const stopMutation = useMutation({ mutationFn: () => stopLiveSession(authedFetch, sessionId), onSuccess: invalidate });
  const pauseMutation = useMutation({ mutationFn: () => pauseLiveSession(authedFetch, sessionId), onSuccess: invalidate });
  const resumeMutation = useMutation({ mutationFn: () => resumeLiveSession(authedFetch, sessionId), onSuccess: invalidate });

  const detail = detailQuery.data;
  const polledTimeline = detail?.timeline ?? [];
  const maxPolledSeq = polledTimeline.reduce((m, e) => Math.max(m, e.event_sequence), 0);

  // Prune the queue as polling catches up (so the same event is not shown twice and the queue does not grow).
  useEffect(() => {
    setSseTail((prev) => {
      const next = prev.filter((e) => e.event_sequence > maxPolledSeq);
      return next.length === prev.length ? prev : next;
    });
  }, [maxPolledSeq]);

  // MERGED timeline: polling (DB authoritative, history) + SSE queue (instant, newest).
  const timeline = useMemo(() => {
    const tail = sseTail.filter((e) => e.event_sequence > maxPolledSeq);
    if (tail.length === 0) return polledTimeline;
    return [...polledTimeline, ...tail].sort((a, b) => a.event_sequence - b.event_sequence);
  }, [polledTimeline, sseTail, maxPolledSeq]);

  // Warm-up: the session is active but there is no "processed" bar/trade yet, so the lookback is still filling.
  const sessionActive = ["starting", "live_running", "live_paused"].includes(
    String(detail?.session?.status || "").toLowerCase()
  );
  const hasProcessed = timeline.some(
    (e) =>
      (e.type === "bar_processed" && (e.payload as Record<string, unknown>)?.status === "processed") ||
      e.type === "trade_closed" ||
      e.type === "trade_opened"
  );
  const warmupActive = sessionActive && !hasProcessed;

  // Subscription time limit: started_at + max_duration_seconds -> remaining time.
  const maxDurationSeconds = detail?.session?.max_duration_seconds ?? null;
  const startedAtMs = detail?.session?.started_at ? Date.parse(detail.session.started_at) : null;

  // KPIs are derived from the merged timeline -> instant via SSE, guaranteed via polling.
  const lastBarFromTimeline = (() => {
    for (let i = timeline.length - 1; i >= 0; i -= 1) {
      const e = timeline[i];
      const bom = (e.payload as Record<string, unknown>)?.bar_open_ms;
      // bar_processed = a really processed bar; session_started = the start placeholder
      // (the last closed bar is shown until the first live bar arrives).
      if ((e.type === "bar_processed" || e.type === "session_started") && typeof bom === "number") return bom;
    }
    return null;
  })();
  const equityFromTimeline = (() => {
    for (let i = timeline.length - 1; i >= 0; i -= 1) {
      const eq = (timeline[i].payload as Record<string, unknown>)?.equity;
      if (typeof eq === "number") return eq;
    }
    return null;
  })();
  const effectiveEquity = equityFromTimeline ?? detail?.result?.final_equity ?? null;

  return {
    detailQuery,
    session: detail?.session,
    timeline,
    trades: detail?.recent_trades ?? [],
    result: detail?.result ?? null,
    connStatus,
    warmupActive,
    latestEquity: effectiveEquity,
    lastBarMs: lastBarFromTimeline,
    maxDurationSeconds,
    startedAtMs,
    sessionActive,
    stopLive: stopMutation.mutate,
    pauseLive: pauseMutation.mutate,
    resumeLive: resumeMutation.mutate,
    controlPending: stopMutation.isPending || pauseMutation.isPending || resumeMutation.isPending
  };
}
