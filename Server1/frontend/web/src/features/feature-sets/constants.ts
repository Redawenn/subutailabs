import {
  type BinaryOp,
  type CompareOp,
  type LogicOp,
  type NodeType,
  type SourceField,
  type TransformOp,
  type WindowOp
} from "./model/types";

export const SYMBOL_OPTIONS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"];

export const SOURCE_OPTIONS: Array<{ value: SourceField; label: string }> = [
  { value: "price_open", label: "Price Open" },
  { value: "price_high", label: "Price High" },
  { value: "price_low", label: "Price Low" },
  { value: "price_close", label: "Price Close" },
  { value: "price_volume", label: "Price Volume" },
  { value: "quote_volume", label: "Quote Volume" },
  { value: "taker_buy_base", label: "Taker Buy Base" },
  { value: "taker_buy_quote", label: "Taker Buy Quote" },
  { value: "trade_count", label: "Trade Count" },
  { value: "vwap", label: "VWAP" },
  { value: "price_std", label: "Price Std" },
  { value: "qty_mean", label: "Qty Mean" },
  { value: "qty_std", label: "Qty Std" },
  { value: "qty_p90", label: "Qty P90" },
  { value: "qty_p99", label: "Qty P99" },
  { value: "max_qty", label: "Max Qty" },
  { value: "sell_qty", label: "Sell Qty" },
  { value: "taker_imbalance", label: "Taker Imbalance" },
  { value: "early_buy_qty", label: "Early Buy Qty" },
  { value: "early_sell_qty", label: "Early Sell Qty" },
  { value: "late_buy_qty", label: "Late Buy Qty" },
  { value: "late_sell_qty", label: "Late Sell Qty" },
  { value: "large_trade_ratio", label: "Large Trade Ratio" },
  { value: "first_event_ts", label: "First Event TS" },
  { value: "last_event_ts", label: "Last Event TS" },
  { value: "event_span_ms", label: "Event Span Ms" },
  { value: "has_trade", label: "Has Trade" },
  { value: "metrics_sum_open_interest", label: "Metrics Sum Open Interest" },
  { value: "metrics_sum_open_interest_value", label: "Metrics Sum Open Interest Value" },
  {
    value: "metrics_count_toptrader_long_short_ratio",
    label: "Metrics Count Toptrader Long/Short Ratio"
  },
  {
    value: "metrics_sum_toptrader_long_short_ratio",
    label: "Metrics Sum Toptrader Long/Short Ratio"
  },
  { value: "metrics_count_long_short_ratio", label: "Metrics Count Long/Short Ratio" },
  {
    value: "metrics_sum_taker_long_short_vol_ratio",
    label: "Metrics Sum Taker Long/Short Vol Ratio"
  },
  { value: "mark_price", label: "Mark Price" },
  { value: "index_price", label: "Index Price" },
  { value: "premium_price", label: "Premium Price" },
  { value: "funding_rate", label: "Funding Rate" }
];

export const WINDOW_OP_OPTIONS: Array<{ value: WindowOp; label: string }> = [
  { value: "mean", label: "Mean" },
  { value: "min", label: "Minimum" },
  { value: "max", label: "Maximum" },
  { value: "std", label: "Standard Deviation" },
  { value: "sum", label: "Sum" }
];

export const TRANSFORM_OP_OPTIONS: Array<{ value: TransformOp; label: string }> = [
  { value: "lag", label: "Previous Value (Lag)" },
  { value: "diff", label: "Difference (Diff)" },
  { value: "pct_change", label: "Percent Change" },
  { value: "zscore", label: "Z-Score Normalize" },
  { value: "minmax", label: "Min-Max Normalize" },
  { value: "log", label: "Log" },
  { value: "abs", label: "Absolute Value" },
  { value: "clip", label: "Clamp to Range (Clip)" }
];

export const BINARY_OP_OPTIONS: Array<{ value: BinaryOp; label: string }> = [
  { value: "add", label: "Addition (+)" },
  { value: "sub", label: "Subtraction (-)" },
  { value: "mul", label: "Multiplication (*)" },
  { value: "div", label: "Division (/)" }
];

export const COMPARE_OP_OPTIONS: Array<{ value: CompareOp; label: string }> = [
  { value: "gt", label: "Greater >" },
  { value: "gte", label: "Greater or Equal >=" },
  { value: "lt", label: "Less <" },
  { value: "lte", label: "Less or Equal <=" },
  { value: "eq", label: "Equal ==" },
  { value: "neq", label: "Not Equal !=" }
];

export const LOGIC_OP_OPTIONS: Array<{ value: LogicOp; label: string }> = [
  { value: "and", label: "AND" },
  { value: "or", label: "OR" },
  { value: "not", label: "NOT" }
];

export const NODE_TYPE_OPTIONS: Array<{ value: NodeType; label: string }> = [
  { value: "source", label: "Source" },
  { value: "const", label: "Constant (Const)" },
  { value: "window_op", label: "Window Operation" },
  { value: "transform_op", label: "Transform Operation" },
  { value: "binary_op", label: "Binary Operation" },
  { value: "compare_op", label: "Comparison" },
  { value: "logic_op", label: "Logic" },
  { value: "if_else", label: "Conditional If/Else" },
  { value: "output", label: "Output" }
];

export const NODE_TYPE_SHORT_LABEL: Record<NodeType, string> = {
  source: "Source",
  const: "Const",
  window_op: "Window",
  transform_op: "Transform",
  binary_op: "Binary",
  compare_op: "Compare",
  logic_op: "Logic",
  if_else: "IfElse",
  output: "Output"
};
