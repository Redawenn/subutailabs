import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List


BASIC_TIMEFRAME = "5m"
BASIC_TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h"]
BASIC_ALLOWED_SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"]
BASIC_PROVIDER = "Binance"
BASIC_MARKET_TYPE = "Crypto Futures"
BASIC_DEFAULT_DATA_SOURCES = ["ohlcv", "aggtrade", "metrics", "markprice"]
BASIC_DEFAULT_SOURCE_GROUPS = ["aggtrade", "metrics", "markprice"]

BASIC_STRATEGY_TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "balanced_starter",
        "label": "Balanced Starter",
        "description": "Core momentum and volatility mix for first runs.",
    },
    {
        "key": "trend_following",
        "label": "Trend Following",
        "description": "Trend continuation template with smoothed momentum.",
    },
    {
        "key": "mean_reversion",
        "label": "Mean Reversion",
        "description": "Reversion-focused template around normalized price moves.",
    },
    {
        "key": "volatility_breakout",
        "label": "Volatility Breakout",
        "description": "Breakout bias with volatility expansion signal.",
    },
]

BASIC_RULE_BASED_TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "rb_mean_reversion_long",
        "label": "Mean Reversion Long",
        "description": "Long-only pullback entry with RSI and z-score recovery exits.",
        "direction": "long_only",
    },
    {
        "key": "rb_trend_long_short",
        "label": "Trend Long-Short",
        "description": "Bidirectional momentum template using trend crosses around zero.",
        "direction": "long_short",
    },
    {
        "key": "rb_vol_breakout_long",
        "label": "Volatility Breakout Long",
        "description": "Long-only breakout entries on volatility expansion.",
        "direction": "long_only",
    },
]

BASIC_PREDICTION_TARGETS: List[Dict[str, Any]] = [
    {
        "key": "price_direction",
        "label": "Price Direction",
        "description": "Three-class direction target (short / neutral / long).",
        "horizon_bars": 3,
        "upper_threshold": 0.002,
        "lower_threshold": -0.002,
    },
    {
        "key": "strong_move",
        "label": "Strong Move",
        "description": "Binary long-short target focused on stronger moves.",
        "horizon_bars": 3,
        "upper_threshold": 0.004,
        "lower_threshold": -0.004,
    },
]

BASIC_MODEL_PRESETS: List[Dict[str, Any]] = [
    {"key": "fast", "label": "Fast", "description": "Faster training, lighter capacity."},
    {"key": "balanced", "label": "Balanced", "description": "Default balanced LightGBM setup."},
    {"key": "deeper", "label": "Deeper", "description": "Higher-capacity model preset."},
]

BASIC_DEFAULT_COSTS: Dict[str, float] = {
    "min_expected_net_return_pct": 0.01,
    "min_signal_strength": 0.5,
    "uncertainty_floor_pct": 0.01,
    "commission_pct": 0.10,
    "spread_pct": 0.01,
    "slippage_pct": 0.02,
    # Wallet (balance-based sizing): notional = equity_fraction * equity * leverage.
    "initial_balance": 10000.0,
    "equity_fraction": 0.10,
    "leverage": 1.0,
}


def build_basic_options_payload() -> Dict[str, Any]:
    return {
        "timeframe": BASIC_TIMEFRAME,
        "timeframes": list(BASIC_TIMEFRAMES),
        "symbols": list(BASIC_ALLOWED_SYMBOLS),
        "strategy_templates": list(BASIC_STRATEGY_TEMPLATES),
        "rule_based_templates": list(BASIC_RULE_BASED_TEMPLATES),
        "prediction_targets": list(BASIC_PREDICTION_TARGETS),
        "model_presets": list(BASIC_MODEL_PRESETS),
        "default_costs": dict(BASIC_DEFAULT_COSTS),
        "default_notify_on_completion": True,
    }


def build_basic_dataset_name(symbol: str, timeframe: str = BASIC_TIMEFRAME) -> str:
    tf = str(timeframe or BASIC_TIMEFRAME).strip().lower()
    return _basic_name(f"{_normalize_symbol(symbol)} {tf} Dataset")


def build_basic_feature_set_name(symbol: str, strategy_template: str) -> str:
    return _basic_name(f"{_normalize_symbol(symbol)} {strategy_template} Feature Set")


def build_basic_label_set_name(symbol: str, prediction_target: str) -> str:
    return _basic_name(f"{_normalize_symbol(symbol)} {prediction_target} Label Set")


def build_basic_model_name(symbol: str, model_preset: str) -> str:
    return _basic_name(f"{_normalize_symbol(symbol)} {model_preset} LightGBM")


def build_basic_rule_based_strategy_name(symbol: str, rule_template: str) -> str:
    return _basic_name(f"{_normalize_symbol(symbol)} {rule_template} Strategy")


def build_basic_feature_plan_ui_spec(strategy_template: str) -> Dict[str, Any]:
    key = str(strategy_template or "").strip().lower()
    if key == "balanced_starter":
        return {
            "cards": [
                _select_card("card_sel_rsi", "rsi", "rsi"),
                _select_card("card_sel_ema", "ema", "ema"),
                {
                    "card_id": "card_graph_volatility_ratio",
                    "mode": "create",
                    "feature_name": "volatility_ratio",
                    "nodes": [
                        {"id": "high_src", "type": "source", "source": "price_high"},
                        {"id": "low_src", "type": "source", "source": "price_low"},
                        {"id": "close_src", "type": "source", "source": "price_close"},
                        {"id": "range_sub", "type": "binary_op", "op": "sub", "left": "high_src", "right": "low_src"},
                        {"id": "ratio_div", "type": "binary_op", "op": "div", "left": "range_sub", "right": "close_src"},
                        {"id": "out", "type": "output", "input": "ratio_div"},
                    ],
                },
            ]
        }
    if key == "trend_following":
        return {
            "cards": [
                _select_card("card_sel_ema", "ema", "ema"),
                {
                    "card_id": "card_graph_trend_momentum",
                    "mode": "create",
                    "feature_name": "trend_momentum_3",
                    "nodes": [
                        {"id": "close_src", "type": "source", "source": "price_close"},
                        {"id": "mom", "type": "transform_op", "op": "pct_change", "input": "close_src", "periods": 3},
                        {"id": "smooth", "type": "window_op", "op": "mean", "input": "mom", "window": 3},
                        {"id": "out", "type": "output", "input": "smooth"},
                    ],
                },
            ]
        }
    if key == "mean_reversion":
        return {
            "cards": [
                _select_card("card_sel_rsi", "rsi", "rsi"),
                {
                    "card_id": "card_graph_reversion_z",
                    "mode": "create",
                    "feature_name": "close_zscore_20",
                    "nodes": [
                        {"id": "close_src", "type": "source", "source": "price_close"},
                        {"id": "z", "type": "transform_op", "op": "zscore", "input": "close_src", "window": 20},
                        {"id": "out", "type": "output", "input": "z"},
                    ],
                },
            ]
        }
    if key == "volatility_breakout":
        return {
            "cards": [
                _select_card("card_sel_atr", "atr", "atr"),
                {
                    "card_id": "card_graph_breakout_vol",
                    "mode": "create",
                    "feature_name": "vol_breakout_24",
                    "nodes": [
                        {"id": "close_src", "type": "source", "source": "price_close"},
                        {"id": "ret", "type": "transform_op", "op": "pct_change", "input": "close_src", "periods": 1},
                        {"id": "std", "type": "window_op", "op": "std", "input": "ret", "window": 24},
                        {"id": "out", "type": "output", "input": "std"},
                    ],
                },
            ]
        }
    raise ValueError(f"Unsupported strategy template: {strategy_template}")


def build_basic_rule_based_template_feature_plan_ui_spec(rule_template: str) -> Dict[str, Any]:
    template = build_basic_rule_based_template(rule_template)
    return build_basic_feature_plan_ui_spec(str(template["feature_template"]))


def build_basic_rule_based_template(rule_template: str) -> Dict[str, Any]:
    key = str(rule_template or "").strip().lower()
    if key == "rb_mean_reversion_long":
        return {
            "feature_template": "mean_reversion",
            "direction": "long_only",
            "entry_rules": [
                {
                    "action": "LONG",
                    "logic": "and",
                    "conditions": [
                        {"left": "close_zscore_20", "operator": "lt", "right": {"kind": "const", "value": -1.0}},
                        {"left": "rsi", "operator": "lt", "right": {"kind": "const", "value": 35.0}},
                    ],
                }
            ],
            "exit_rules": [
                {
                    "logic": "and",
                    "conditions": [
                        {"left": "close_zscore_20", "operator": "gt", "right": {"kind": "const", "value": -0.1}},
                    ],
                },
                {
                    "logic": "and",
                    "conditions": [
                        {"left": "rsi", "operator": "gt", "right": {"kind": "const", "value": 55.0}},
                    ],
                },
            ],
        }
    if key == "rb_trend_long_short":
        return {
            "feature_template": "trend_following",
            "direction": "long_short",
            "entry_rules": [
                {
                    "action": "LONG",
                    "logic": "and",
                    "conditions": [
                        {"left": "trend_momentum_3", "operator": "crosses_above", "right": {"kind": "const", "value": 0.0}},
                    ],
                },
                {
                    "action": "SHORT",
                    "logic": "and",
                    "conditions": [
                        {"left": "trend_momentum_3", "operator": "crosses_below", "right": {"kind": "const", "value": 0.0}},
                    ],
                },
            ],
            "exit_rules": [
                {
                    "logic": "and",
                    "conditions": [
                        {"left": "trend_momentum_3", "operator": "lt", "right": {"kind": "const", "value": 0.0007}},
                        {"left": "trend_momentum_3", "operator": "gt", "right": {"kind": "const", "value": -0.0007}},
                    ],
                }
            ],
        }
    if key == "rb_vol_breakout_long":
        return {
            "feature_template": "volatility_breakout",
            "direction": "long_only",
            "entry_rules": [
                {
                    "action": "LONG",
                    "logic": "and",
                    "conditions": [
                        {"left": "vol_breakout_24", "operator": "gt", "right": {"kind": "const", "value": 0.006}},
                        {"left": "atr", "operator": "gt", "right": {"kind": "const", "value": 0.0}},
                    ],
                }
            ],
            "exit_rules": [
                {
                    "logic": "and",
                    "conditions": [
                        {"left": "vol_breakout_24", "operator": "lt", "right": {"kind": "const", "value": 0.003}},
                    ],
                }
            ],
        }
    raise ValueError(f"Unsupported rule template: {rule_template}")


def build_basic_label_spec(prediction_target: str) -> Dict[str, Any]:
    key = str(prediction_target or "").strip().lower()
    if key == "price_direction":
        return {
            "objective": "direction",
            "output_format": "three_class_classification",
            "direction_mode": "three_class",
            "return_type": "log_return",
            "horizon_bars": 3,
            "upper_threshold": 0.002,
            "lower_threshold": -0.002,
            "neutral_policy": "keep",
        }
    if key == "strong_move":
        return {
            "objective": "direction",
            "output_format": "binary_classification",
            "direction_mode": "binary_long_short",
            "return_type": "log_return",
            "horizon_bars": 3,
            "upper_threshold": 0.004,
            "lower_threshold": -0.004,
        }
    raise ValueError(f"Unsupported prediction target: {prediction_target}")


def build_basic_modeltrainer_preset(model_preset: str) -> Dict[str, Any]:
    key = str(model_preset or "").strip().lower()
    if key == "fast":
        return {
            "lightgbm_params": {
                "learning_rate": 0.08,
                "n_estimators": 140,
                "num_leaves": 31,
                "max_depth": 6,
                "min_child_samples": 40,
                "subsample": 0.9,
                "colsample_bytree": 0.9,
                "reg_lambda": 0.0,
            }
        }
    if key == "balanced":
        return {
            "lightgbm_params": {
                "learning_rate": 0.05,
                "n_estimators": 260,
                "num_leaves": 63,
                "max_depth": 8,
                "min_child_samples": 30,
                "subsample": 0.9,
                "colsample_bytree": 0.9,
                "reg_lambda": 0.1,
            }
        }
    if key == "deeper":
        return {
            "lightgbm_params": {
                "learning_rate": 0.03,
                "n_estimators": 420,
                "num_leaves": 95,
                "max_depth": -1,
                "min_child_samples": 20,
                "subsample": 0.95,
                "colsample_bytree": 0.95,
                "reg_lambda": 0.2,
            }
        }
    raise ValueError(f"Unsupported model preset: {model_preset}")


def _basic_name(prefix: str) -> str:
    timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    return f"Basic {prefix} {timestamp}-{suffix}"


def _normalize_symbol(symbol: str) -> str:
    return str(symbol or "").strip().upper()


def _select_card(card_id: str, builtin_key: str, feature_name: str) -> Dict[str, str]:
    return {
        "card_id": str(card_id),
        "mode": "select",
        "builtin_key": str(builtin_key),
        "feature_name": str(feature_name),
    }
