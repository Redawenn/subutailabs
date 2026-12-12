import { type LiveChartCandle } from "@/shared/lib/schemas-live";

// Snaps a timestamp to the start of the selected TF bucket (marker snapping + rollup).
export function snapToTf(ts: number, tfMs: number): number {
  return Math.floor(ts / tfMs) * tfMs;
}

/**
 * base (REST/buffer, TF-aligned; closed ones are authoritative) + live (raw 1s candles) ->
 * candles of the selected TF. Prices (O/H/L/C) update live; closed base candles are NOT ALTERED.
 * Volume: kept from base for the forming candle (the last base bucket) (no double counting,
 * refreshed by the 60s reconcile); summed from live 1s candles for NEW buckets after base.
 */
export function rollupToTf(
  base: LiveChartCandle[],
  live: LiveChartCandle[],
  tfMs: number
): LiveChartCandle[] {
  const map = new Map<number, LiveChartCandle>();
  for (const c of base) {
    const b = snapToTf(c.t, tfMs);
    map.set(b, { t: b, o: c.o, h: c.h, l: c.l, c: c.c, v: c.v });
  }
  const lastBaseBucket = base.length ? snapToTf(base[base.length - 1].t, tfMs) : -Infinity;
  for (const c of live) {
    const b = snapToTf(c.t, tfMs);
    if (b < lastBaseBucket) continue; // do not overwrite a closed base candle
    const ex = map.get(b);
    if (!ex) {
      map.set(b, { t: b, o: c.o, h: c.h, l: c.l, c: c.c, v: c.v });
    } else {
      ex.h = Math.max(ex.h, c.h);
      ex.l = Math.min(ex.l, c.l);
      ex.c = c.c;
      if (b !== lastBaseBucket) ex.v += c.v; // in the forming (base) bucket keep the volume from base
    }
  }
  return Array.from(map.values()).sort((a, b) => a.t - b.t);
}
