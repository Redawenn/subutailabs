export function toPercent(numerator: number, denominator: number): string {
  if (denominator <= 0) {
    return "-";
  }
  return `${((numerator / denominator) * 100).toFixed(1)}%`;
}
