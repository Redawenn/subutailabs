import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Set


LABEL_SCHEMA_VERSION = 1
LABEL_ENGINE_VERSION = "label-engine-1.0.0"

LABEL_OBJECTIVES: Set[str] = {
    "future_return",
    "direction",
    "long_tp_sl_outcome",
    "short_tp_sl_outcome",
}
LABEL_OUTPUT_FORMATS: Set[str] = {
    "regression",
    "binary_classification",
    "three_class_classification",
    "multi_class_classification",
}
RETURN_TYPES: Set[str] = {"log_return", "percent_return"}
DIRECTION_MODES: Set[str] = {
    "three_class",
    "binary_long",
    "binary_short",
    "binary_long_short",
}
NEUTRAL_POLICIES: Set[str] = {"keep", "drop", "map_to_negative"}
TP_SL_NO_TOUCH_POLICIES: Set[str] = {
    "drop",
    "map_to_loss",
    "keep_as_neutral",
    "keep_as_timeout",
}
TP_SL_TIE_BREAK_POLICIES: Set[str] = {
    "conservative_sl_wins",
    "optimistic_tp_wins",
    "drop_ambiguous",
    "keep_ambiguous",
}

SOURCE_ALIASES: Dict[str, str] = {
    "ohlcv.open": "price_open",
    "ohlcv.high": "price_high",
    "ohlcv.low": "price_low",
    "ohlcv.close": "price_close",
    "aggtrade.open": "price_open",
    "aggtrade.high": "price_high",
    "aggtrade.low": "price_low",
    "aggtrade.close": "price_close",
    "aggtrade.vwap": "vwap",
    "mark.mark_price": "mark_price",
    "mark.index_price": "index_price",
    "price_open": "price_open",
    "price_high": "price_high",
    "price_low": "price_low",
    "price_close": "price_close",
    "vwap": "vwap",
    "mark_price": "mark_price",
    "index_price": "index_price",
}

SOURCE_GROUP_BY_RUNTIME_FIELD: Dict[str, str] = {
    "price_open": "aggtrade",
    "price_high": "aggtrade",
    "price_low": "aggtrade",
    "price_close": "aggtrade",
    "vwap": "aggtrade",
    "mark_price": "markprice",
    "index_price": "markprice",
}


class LabelCompileError(ValueError):
    def __init__(self, message: str, *, details: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.message = str(message)
        self.details = list(details or [])


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def build_label_spec_hash(
    canonical_label_spec: Dict[str, Any],
    *,
    schema_version: int = LABEL_SCHEMA_VERSION,
    label_engine_version: str = LABEL_ENGINE_VERSION,
) -> str:
    raw = canonical_json_bytes(canonical_label_spec)
    suffix = f"|{int(schema_version)}|{str(label_engine_version)}".encode("ascii")
    return hashlib.sha256(raw + suffix).hexdigest()


def compile_label_spec(
    label_spec: Dict[str, Any],
    *,
    schema_version: int = LABEL_SCHEMA_VERSION,
    label_engine_version: str = LABEL_ENGINE_VERSION,
) -> Dict[str, Any]:
    if not isinstance(label_spec, dict):
        raise LabelCompileError("label_spec must be a dict")

    objective = _normalize_choice(label_spec.get("objective"), "objective")
    if objective not in LABEL_OBJECTIVES:
        raise LabelCompileError(f"Unsupported label objective: {objective}")

    if objective == "future_return":
        canonical = _compile_future_return(label_spec)
    elif objective == "direction":
        canonical = _compile_direction(label_spec)
    elif objective in {"long_tp_sl_outcome", "short_tp_sl_outcome"}:
        canonical = _compile_tp_sl(label_spec, objective=objective)
    else:
        raise LabelCompileError(f"Unsupported label objective: {objective}")

    canonical["version"] = int(schema_version)
    canonical["label_engine_version"] = str(label_engine_version)
    required_source_fields = _required_source_fields(canonical)
    required_source_groups = _required_source_groups(required_source_fields)
    target_column = "label"
    label_spec_hash = build_label_spec_hash(
        canonical,
        schema_version=schema_version,
        label_engine_version=label_engine_version,
    )

    return {
        "schema_version": int(schema_version),
        "label_engine_version": str(label_engine_version),
        "canonical_label_spec": canonical,
        "label_spec_hash": label_spec_hash,
        "objective": str(canonical["objective"]),
        "output_format": str(canonical["output_format"]),
        "target_column": target_column,
        "class_mapping": dict(canonical.get("class_mapping") or {}),
        "required_source_fields": required_source_fields,
        "required_source_groups": required_source_groups,
        "horizon_bars": int(canonical["horizon_bars"]),
        "warnings": _build_warnings(canonical),
    }


def _compile_future_return(raw: Dict[str, Any]) -> Dict[str, Any]:
    output_format = _normalize_output(raw.get("output_format") or "regression")
    if output_format != "regression":
        raise LabelCompileError("Future Return produces regression output only")

    return_type = _normalize_choice(raw.get("return_type") or "log_return", "return_type")
    if return_type not in RETURN_TYPES:
        raise LabelCompileError(f"Invalid return_type: {return_type}")
    horizon_bars = _positive_int(raw.get("horizon_bars") or 3, "horizon_bars")

    # SYSTEM INVARIANT: the broker trades open[t+1] -> open[entry+horizon] (open-to-open).
    # Entry/exit time and price are not user choices; price_source/compare are not read
    # from the input but fixed. Whatever the UI/API/old spec sends, parity with the broker holds.
    return {
        "objective": "future_return",
        "output_format": "regression",
        "price_source": "price_open",
        "return_type": return_type,
        "target_unit": "bps",
        "horizon_bars": horizon_bars,
        "compare": {"from": "open_t_plus_1", "to": "open_t_plus_h"},
        "class_mapping": {},
    }


def _compile_direction(raw: Dict[str, Any]) -> Dict[str, Any]:
    direction_mode = _normalize_choice(raw.get("direction_mode") or "three_class", "direction_mode")
    if direction_mode not in DIRECTION_MODES:
        raise LabelCompileError(f"Invalid direction_mode: {direction_mode}")

    default_output = "three_class_classification" if direction_mode == "three_class" else "binary_classification"
    output_format = _normalize_output(raw.get("output_format") or default_output)
    if direction_mode == "three_class" and output_format != "three_class_classification":
        raise LabelCompileError("Direction three_class mode requires three_class_classification")
    if direction_mode != "three_class" and output_format != "binary_classification":
        raise LabelCompileError("Direction binary mode requires binary_classification")

    return_type = _normalize_choice(raw.get("return_type") or "log_return", "return_type")
    if return_type not in {"log_return", "percent_return"}:
        raise LabelCompileError("Direction return_type must be log_return or percent_return")
    horizon_bars = _positive_int(raw.get("horizon_bars") or 3, "horizon_bars")

    upper = _positive_float(raw.get("upper_threshold") or 0.002, "upper_threshold")
    lower = _negative_float(raw.get("lower_threshold") or -0.002, "lower_threshold")
    neutral_policy = _normalize_choice(raw.get("neutral_policy") or "keep", "neutral_policy")
    if neutral_policy not in NEUTRAL_POLICIES:
        raise LabelCompileError(f"Invalid neutral_policy: {neutral_policy}")
    if direction_mode == "binary_long_short":
        neutral_policy = "drop"
    if direction_mode == "three_class" and neutral_policy != "keep":
        raise LabelCompileError("Direction three_class requires neutral_policy keep")

    # SYSTEM INVARIANT: entry at open[t+1], direction return open[entry]->open[entry+horizon].
    # price_source/entry_offset are not read from the input; they are fixed for broker parity.
    return {
        "objective": "direction",
        "output_format": output_format,
        "price_source": "price_open",
        "return_type": return_type,
        "target_unit": "class",
        "horizon_bars": horizon_bars,
        "entry_offset_bars": 1,
        "direction_mode": direction_mode,
        "upper_threshold": upper,
        "lower_threshold": lower,
        "neutral_policy": neutral_policy,
        "class_mapping": _direction_class_mapping(direction_mode),
    }


def _compile_tp_sl(raw: Dict[str, Any], *, objective: str) -> Dict[str, Any]:
    output_format = _normalize_output(raw.get("output_format") or "binary_classification")
    if output_format == "regression":
        raise LabelCompileError("TP/SL objective does not produce regression output")
    if output_format not in {
        "binary_classification",
        "three_class_classification",
        "multi_class_classification",
    }:
        raise LabelCompileError(f"Invalid output_format for TP/SL: {output_format}")

    # SYSTEM INVARIANT: the broker enters at the next bar's open (no look-ahead). The label entry
    # is fixed too: entry = open[t+1] (source=price_open, offset_bars=1). It is not read from the input.
    horizon_bars = _positive_int(raw.get("horizon_bars") or 3, "horizon_bars")
    take_profit = _compile_barrier_value(raw.get("take_profit"), fallback_value=0.003, field_name="take_profit")
    stop_loss = _compile_barrier_value(raw.get("stop_loss"), fallback_value=0.002, field_name="stop_loss")
    no_touch_policy = _normalize_choice(raw.get("no_touch_policy") or "drop", "no_touch_policy")
    if no_touch_policy not in TP_SL_NO_TOUCH_POLICIES:
        raise LabelCompileError(f"Invalid no_touch_policy: {no_touch_policy}")
    tie_break_policy = _normalize_choice(raw.get("tie_break_policy") or "conservative_sl_wins", "tie_break_policy")
    if tie_break_policy not in TP_SL_TIE_BREAK_POLICIES:
        raise LabelCompileError(f"Invalid tie_break_policy: {tie_break_policy}")

    if output_format == "binary_classification":
        if no_touch_policy not in {"drop", "map_to_loss"}:
            raise LabelCompileError("Binary TP/SL output requires no_touch drop or map_to_loss")
        if tie_break_policy == "keep_ambiguous":
            raise LabelCompileError("Ambiguous class requires multi_class_classification")
    if output_format == "three_class_classification":
        if no_touch_policy != "keep_as_neutral":
            raise LabelCompileError("3-class TP/SL output requires no_touch keep_as_neutral")
        if tie_break_policy == "keep_ambiguous":
            raise LabelCompileError("Ambiguous class requires multi_class_classification")
    if output_format == "multi_class_classification":
        if no_touch_policy != "keep_as_timeout":
            raise LabelCompileError("Multi-class TP/SL output requires no_touch keep_as_timeout")

    side = "long" if objective == "long_tp_sl_outcome" else "short"
    return {
        "objective": objective,
        "output_format": output_format,
        "side": side,
        "target_unit": "class",
        "entry": {"source": "price_open", "offset_bars": 1},
        "horizon_bars": horizon_bars,
        "take_profit": take_profit,
        "stop_loss": stop_loss,
        "no_touch_policy": no_touch_policy,
        "tie_break_policy": tie_break_policy,
        "high_source": "price_high",
        "low_source": "price_low",
        "class_mapping": _tp_sl_class_mapping(output_format),
    }


def _compile_barrier_value(raw: Any, *, fallback_value: float, field_name: str) -> Dict[str, Any]:
    payload = raw if isinstance(raw, dict) else {}
    value = _positive_float(payload.get("value") if "value" in payload else fallback_value, f"{field_name}.value")
    kind = _normalize_choice(payload.get("type") or "percent", f"{field_name}.type")
    if kind not in {"percent", "bps"}:
        raise LabelCompileError(f"{field_name}.type must be percent or bps")
    if kind == "bps":
        value = value / 10_000.0
        kind = "percent"
    return {"type": kind, "value": value}


def _required_source_fields(canonical: Dict[str, Any]) -> List[str]:
    objective = str(canonical.get("objective") or "")
    fields: List[str] = []
    if objective in {"future_return", "direction"}:
        fields.append(str(canonical["price_source"]))
    elif objective in {"long_tp_sl_outcome", "short_tp_sl_outcome"}:
        entry = canonical.get("entry") if isinstance(canonical.get("entry"), dict) else {}
        fields.extend([str(entry.get("source") or "price_close"), "price_high", "price_low"])
    seen = set()
    ordered = []
    for field in fields:
        if field in seen:
            continue
        seen.add(field)
        ordered.append(field)
    return ordered


def _required_source_groups(required_fields: List[str]) -> List[str]:
    groups = set()
    unknown = []
    for field in required_fields:
        group = SOURCE_GROUP_BY_RUNTIME_FIELD.get(field)
        if group is None:
            unknown.append(field)
            continue
        groups.add(group)
    if unknown:
        raise LabelCompileError(f"Unknown label source fields: {unknown}")
    return [group for group in ["aggtrade", "markprice"] if group in groups]


def _build_warnings(canonical: Dict[str, Any]) -> List[Dict[str, Any]]:
    warnings: List[Dict[str, Any]] = []
    horizon = int(canonical.get("horizon_bars") or 0)
    if horizon == 1:
        warnings.append({"code": "short_horizon", "message": "Horizon is 1 bar; the signal may be noisy"})
    if horizon >= 24:
        warnings.append({"code": "long_horizon", "message": "The horizon may be long"})
    return warnings


def _direction_class_mapping(direction_mode: str) -> Dict[str, str]:
    if direction_mode == "three_class":
        return {"-1": "short", "0": "neutral", "1": "long"}
    if direction_mode == "binary_short":
        return {"0": "not_short", "1": "short"}
    if direction_mode == "binary_long_short":
        return {"0": "short", "1": "long"}
    return {"0": "not_long", "1": "long"}


def _tp_sl_class_mapping(output_format: str) -> Dict[str, str]:
    if output_format == "binary_classification":
        return {"0": "sl_first_loss", "1": "tp_first_win"}
    if output_format == "three_class_classification":
        return {"-1": "sl_first_loss", "0": "no_touch", "1": "tp_first_win"}
    return {"0": "sl_first_loss", "1": "timeout", "2": "tp_first_win", "3": "ambiguous"}


def _normalize_source(value: Any, field_name: str) -> str:
    raw = _normalize_choice(value, field_name)
    runtime = SOURCE_ALIASES.get(raw)
    if runtime is None:
        raise LabelCompileError(f"Unsupported {field_name}: {raw}")
    return runtime


def _normalize_output(value: Any) -> str:
    raw = _normalize_choice(value, "output_format")
    aliases = {
        "binary": "binary_classification",
        "binaryclassification": "binary_classification",
        "classification": "binary_classification",
        "three_class": "three_class_classification",
        "3_class": "three_class_classification",
        "three_class_classification": "three_class_classification",
        "multiclass": "multi_class_classification",
        "multi_class": "multi_class_classification",
        "multi_class_classification": "multi_class_classification",
        "regression": "regression",
    }
    normalized = aliases.get(raw, raw)
    if normalized not in LABEL_OUTPUT_FORMATS:
        raise LabelCompileError(f"Invalid output_format: {value}")
    return normalized


def _normalize_choice(value: Any, field_name: str) -> str:
    raw = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not raw:
        raise LabelCompileError(f"{field_name} must not be empty")
    return raw


def _positive_int(value: Any, field_name: str) -> int:
    try:
        out = int(value)
    except Exception as exc:
        raise LabelCompileError(f"{field_name} must be an integer") from exc
    if out <= 0:
        raise LabelCompileError(f"{field_name} must be positive")
    return out


def _positive_float(value: Any, field_name: str) -> float:
    out = _finite_float(value, field_name)
    if out <= 0.0:
        raise LabelCompileError(f"{field_name} must be positive")
    return out


def _negative_float(value: Any, field_name: str) -> float:
    out = _finite_float(value, field_name)
    if out >= 0.0:
        raise LabelCompileError(f"{field_name} must be negative")
    return out


def _finite_float(value: Any, field_name: str) -> float:
    try:
        out = float(value)
    except Exception as exc:
        raise LabelCompileError(f"{field_name} must be numeric") from exc
    if not math.isfinite(out):
        raise LabelCompileError(f"{field_name} must be finite")
    return float(out)
