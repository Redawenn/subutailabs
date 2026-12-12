export const DEBUG_ARTIFACT_KEYS = new Set(["debug_log"]);
export const PREVIEWABLE_ARTIFACT_TYPES = new Set(["parquet", "csv", "json", "jsonl"]);
export const TRADES_ARTIFACT_PRIORITY = [
  "paperbroker_trades_closed",
  "paperbroker_fills",
  "paperbroker_positions"
] as const;
export const SIGNALS_ARTIFACT_PRIORITY = [
  "oof_predictions"
] as const;
