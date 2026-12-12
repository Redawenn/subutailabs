export type HistogramBin = { from: number; to: number; center: number; count: number };

// Splits numbers into binCount equal-width buckets over [min,max]. For the return distribution
// histogram (e.g. trade net_bps). Pure function — no I/O.
export function binValues(values: number[], binCount = 20): HistogramBin[] {
  const nums = values.filter((v) => Number.isFinite(v));
  if (nums.length === 0) return [];
  let min = Math.min(...nums);
  let max = Math.max(...nums);
  if (min === max) {
    min -= 0.5;
    max += 0.5;
  }
  const n = Math.max(1, Math.floor(binCount));
  const width = (max - min) / n;
  const bins: HistogramBin[] = Array.from({ length: n }, (_, i) => {
    const from = min + i * width;
    const to = from + width;
    return { from, to, center: (from + to) / 2, count: 0 };
  });
  for (const v of nums) {
    let idx = Math.floor((v - min) / width);
    if (idx < 0) idx = 0;
    if (idx >= n) idx = n - 1;
    bins[idx].count += 1;
  }
  return bins;
}

// Index of the bucket whose center is closest to a value (for the markLine category position).
export function nearestBinIndex(bins: HistogramBin[], value: number): number {
  let best = 0;
  let bestDist = Infinity;
  for (let i = 0; i < bins.length; i++) {
    const d = Math.abs(bins[i].center - value);
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  }
  return best;
}
