import {
  type LiveSessionEvent,
  type LiveSessionTradeRow
} from "@/shared/lib/schemas-live";

export type Marker = {
  ts: number;
  price: number;
  kind: "entry" | "exit";
  side: "long" | "short";
  win: boolean;
};

export function tsToMs(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const p = Date.parse(value);
    return Number.isFinite(p) ? p : null;
  }
  return null;
}

// Closed trades + entries of positions that are still open (trade_opened) -> marker list.
export function buildMarkers(trades: LiveSessionTradeRow[], timeline: LiveSessionEvent[]): Marker[] {
  const markers: Marker[] = [];
  const closedIds = new Set<string>();
  for (const t of trades) {
    closedIds.add(t.trade_id);
    const win = Number(t.net_bps ?? 0) > 0;
    const side = t.side === "long" ? "long" : "short";
    const entryMs = tsToMs(t.entry_ts);
    if (entryMs !== null) markers.push({ ts: entryMs, price: t.entry_price, kind: "entry", side, win });
    const exitMs = tsToMs(t.exit_ts);
    if (exitMs !== null && t.exit_price !== null && t.exit_price !== undefined) {
      markers.push({ ts: exitMs, price: t.exit_price, kind: "exit", side, win });
    }
  }
  // Entries of open positions that have NOT CLOSED yet (trade_opened event).
  for (const e of timeline) {
    if (e.type !== "trade_opened") continue;
    const p = e.payload as Record<string, unknown>;
    const tid = String(p?.trade_id ?? "");
    if (!tid || closedIds.has(tid)) continue;
    const entryMs = tsToMs(p?.entry_ts);
    const price = Number(p?.entry_price ?? 0);
    if (entryMs === null || !Number.isFinite(price) || price <= 0) continue;
    const side = String(p?.side) === "long" ? "long" : "short";
    markers.push({ ts: entryMs, price, kind: "entry", side, win: false });
  }
  return markers;
}

// Snap ts (entry/exit time) to the nearest (<=) candle time within the window (binary search).
export function snapCategory(ts: number, times: number[]): number | null {
  let lo = 0;
  let hi = times.length - 1;
  let res = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] <= ts) {
      res = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }
  return res < 0 ? null : times[res];
}
