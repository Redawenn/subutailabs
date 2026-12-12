export type FeatureMode = "create" | "select";
export type WizardStep = 1 | 2 | 3;

export type NodeType =
  | "source"
  | "const"
  | "window_op"
  | "transform_op"
  | "binary_op"
  | "compare_op"
  | "logic_op"
  | "if_else"
  | "output";

export type BuiltinFeature = string;

export type SourceField =
  | "price_open"
  | "price_high"
  | "price_low"
  | "price_close"
  | "price_volume"
  | "quote_volume"
  | "taker_buy_base"
  | "taker_buy_quote"
  | "trade_count"
  | "vwap"
  | "price_std"
  | "qty_mean"
  | "qty_std"
  | "qty_p90"
  | "qty_p99"
  | "max_qty"
  | "sell_qty"
  | "taker_imbalance"
  | "early_buy_qty"
  | "early_sell_qty"
  | "late_buy_qty"
  | "late_sell_qty"
  | "large_trade_ratio"
  | "first_event_ts"
  | "last_event_ts"
  | "event_span_ms"
  | "has_trade"
  | "metrics_sum_open_interest"
  | "metrics_sum_open_interest_value"
  | "metrics_count_toptrader_long_short_ratio"
  | "metrics_sum_toptrader_long_short_ratio"
  | "metrics_count_long_short_ratio"
  | "metrics_sum_taker_long_short_vol_ratio"
  | "mark_price"
  | "index_price"
  | "premium_price"
  | "funding_rate";

export type WindowOp = "mean" | "min" | "max" | "std" | "sum";
export type TransformOp = "log" | "abs" | "clip" | "zscore" | "minmax" | "lag" | "diff" | "pct_change";
export type BinaryOp = "add" | "sub" | "mul" | "div";
export type CompareOp = "gt" | "gte" | "lt" | "lte" | "eq" | "neq";
export type LogicOp = "and" | "or" | "not";

export type FeatureNode = {
  id: string;
  type: NodeType;
  source?: SourceField;
  op?: WindowOp | TransformOp | BinaryOp | CompareOp | LogicOp;
  input?: string;
  left?: string;
  right?: string;
  cond?: string;
  then_input?: string;
  else_input?: string;
  value?: number | string;
  window?: number | string;
  periods?: number | string;
  min_value?: number | string;
  max_value?: number | string;
  ui?: {
    position?: {
      x: number;
      y: number;
    };
  };
};

export type FeatureCard = {
  id: string;
  mode: FeatureMode;
  builtinKey: BuiltinFeature;
  builtinParams?: Record<string, string | number | boolean>;
  builtinOutput?: string;
  featureName: string;
  nodes: FeatureNode[];
  createCompleted: boolean;
  createCollapsed: boolean;
  ui?: {
    viewport?: {
      x: number;
      y: number;
      zoom: number;
    };
  };
};
