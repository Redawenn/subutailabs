"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { type LiveChartCandle } from "@/shared/lib/schemas-live";
import { getLiveChartHistory, type AuthedFetch } from "../api/live-sessions-api";
import { useLiveChartStream } from "./use-live-chart-stream";
import { rollupToTf } from "../lib/chart-rollup";
import { chartTfToMs, isChartTimeframe, type ChartTimeframe } from "../lib/chart-timeframes";

type Params = {
  sessionId: string;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  active: boolean;
  defaultTf: string;
};

const HISTORY_LIMIT = 400;
const RECONCILE_MS = 60_000; // REST history reconcile (refresh closed candles / SSE gaps)

// Live chart data controller: TF state + REST history (react-query, reconcile) +
// live 1s (SSE) -> rollup to the selected TF. Keeps the rollup/history logic out of the component
// (300-line limit). The returned `candles` are in the selected TF, `tfMs` is for marker snapping.
export function useLiveChartController({
  sessionId,
  authedFetch,
  isLoaded,
  isSignedIn,
  active,
  defaultTf
}: Params) {
  const initialTf: ChartTimeframe = isChartTimeframe(defaultTf) ? defaultTf : "1m";
  const [tf, setTf] = useState<ChartTimeframe>(initialTf);

  const historyQuery = useQuery({
    queryKey: ["live-chart-history", sessionId, tf],
    queryFn: () => getLiveChartHistory(authedFetch, sessionId, tf, HISTORY_LIMIT),
    enabled: active && isLoaded && isSignedIn && Boolean(sessionId),
    refetchInterval: RECONCILE_MS,
    staleTime: 0
  });

  const { candles: live1s, connStatus } = useLiveChartStream({
    sessionId,
    authedFetch,
    isLoaded,
    isSignedIn,
    enabled: active
  });

  const tfMs = chartTfToMs(tf);
  const base = historyQuery.data?.candles;
  const candles: LiveChartCandle[] = useMemo(
    () => rollupToTf(base ?? [], live1s, tfMs),
    [base, live1s, tfMs]
  );

  return { candles, connStatus, tf, setTf, tfMs };
}
