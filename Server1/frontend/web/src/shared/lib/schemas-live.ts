import { z } from "zod";

export const liveSessionStatusSchema = z.enum([
  "starting",
  "live_running",
  "live_paused",
  "stopping",
  "stopped",
  "error"
]);

export const liveSessionSummarySchema = z.object({
  session_id: z.string(),
  session_name: z.string().default(""),
  source_run_id: z.string().nullable().optional(),
  model_id: z.string().nullable().optional(),
  symbol: z.string().default(""),
  timeframe: z.string().default(""),
  status: z.string(),
  last_heartbeat_at: z.string().nullable().optional(),
  started_at: z.string().nullable().optional(),
  stopped_at: z.string().nullable().optional(),
  created_at: z.string().nullable().optional(),
  updated_at: z.string().nullable().optional(),
  max_duration_seconds: z.number().nullable().optional(),
  stop_reason: z.string().nullable().optional()
});
export type LiveSessionSummary = z.infer<typeof liveSessionSummarySchema>;

export const liveSessionListSchema = z.object({
  sessions: z.array(liveSessionSummarySchema).default([])
});

export const liveSessionCreateResponseSchema = z.object({
  session_id: z.string(),
  status: z.string()
});

export const liveControlResponseSchema = z.object({
  session_id: z.string(),
  status: z.string()
});

export const liveSessionEventSchema = z.object({
  id: z.number().optional(),
  event_id: z.string(),
  event_sequence: z.number(),
  status: z.string(),
  type: z.string(),
  message: z.string().default(""),
  payload: z.record(z.string(), z.any()).default({}),
  error_code: z.string().nullable().optional(),
  error_message: z.string().nullable().optional(),
  created_at: z.string().nullable().optional()
});
export type LiveSessionEvent = z.infer<typeof liveSessionEventSchema>;

export const liveSessionTradeRowSchema = z.object({
  trade_id: z.string(),
  entry_ts: z.string().nullable().optional(),
  exit_ts: z.string().nullable().optional(),
  side: z.string(),
  entry_price: z.number().default(0),
  exit_price: z.number().nullable().optional(),
  gross_bps: z.number().nullable().optional(),
  fee_bps: z.number().nullable().optional(),
  net_bps: z.number().nullable().optional(),
  hold_bars: z.number().default(0),
  status: z.string(),
  close_reason_code: z.string().nullable().optional()
});
export type LiveSessionTradeRow = z.infer<typeof liveSessionTradeRowSchema>;

export const liveSessionResultSchema = z.object({
  duration_seconds: z.number().default(0),
  stop_reason: z.string().nullable().optional(),
  trade_count: z.number().default(0),
  win_rate_pct: z.number().nullable().optional(),
  avg_net_bps: z.number().nullable().optional(),
  cumulative_net_bps: z.number().nullable().optional(),
  net_pnl_quote: z.number().nullable().optional(),
  gross_pnl_quote: z.number().nullable().optional(),
  sharpe: z.number().nullable().optional(),
  sortino: z.number().nullable().optional(),
  calmar: z.number().nullable().optional(),
  profit_factor: z.number().nullable().optional(),
  max_drawdown_bps: z.number().nullable().optional(),
  max_drawdown_quote: z.number().nullable().optional(),
  final_equity: z.number().nullable().optional(),
  total_return_pct: z.number().nullable().optional(),
  artifact_root_path: z.string().nullable().optional(),
  results_dir: z.string().nullable().optional(),
  paperbroker_dir: z.string().nullable().optional(),
  live_summary_path: z.string().nullable().optional(),
  equity_curve_path: z.string().nullable().optional(),
  summary: z.record(z.string(), z.any()).default({}),
  equity_curve: z.record(z.string(), z.any()).default({}),
  created_at: z.string().nullable().optional()
});
export type LiveSessionResult = z.infer<typeof liveSessionResultSchema>;

export const liveSessionDetailSchema = z.object({
  session: liveSessionSummarySchema,
  timeline: z.array(liveSessionEventSchema).default([]),
  recent_trades: z.array(liveSessionTradeRowSchema).default([]),
  result: liveSessionResultSchema.nullable().optional()
});
export type LiveSessionDetail = z.infer<typeof liveSessionDetailSchema>;

export const liveSessionStreamSessionSchema = z.object({
  session_id: z.string(),
  expires_at: z.string()
});

// Live 1s candle (chart SSE): the payload of the backend chart/stream events.
export const liveChartCandleSchema = z.object({
  t: z.number(), // bar_open_ms (second-aligned)
  o: z.number(),
  h: z.number(),
  l: z.number(),
  c: z.number(),
  v: z.number().default(0)
});
export type LiveChartCandle = z.infer<typeof liveChartCandleSchema>;

export const liveChartSnapshotSchema = z.object({
  candles: z.array(liveChartCandleSchema).default([])
});
