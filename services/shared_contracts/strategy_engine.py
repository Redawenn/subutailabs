import hashlib
import json
import math
from typing import Any, Dict, List, Optional, Set, Tuple


STRATEGY_SCHEMA_VERSION = 1
STRATEGY_OP_CATALOG_VERSION = 1

STRATEGY_DIRECTIONS: Set[str] = {"long_only", "short_only", "long_short"}
ENTRY_ACTIONS: Set[str] = {"LONG", "SHORT"}
RULE_LOGICS: Set[str] = {"and", "or"}

OPERATOR_ALIASES = {
    "<": "lt",
    "<=": "lte",
    ">": "gt",
    ">=": "gte",
    "==": "eq",
    "=": "eq",
    "!=": "neq",
    "crosses_above": "crosses_above",
    "crosses_above_0": "crosses_above",
    "crosses above": "crosses_above",
    "crosses_below": "crosses_below",
    "crosses below": "crosses_below",
}
SUPPORTED_OPERATORS: Set[str] = {
    "lt",
    "lte",
    "gt",
    "gte",
    "eq",
    "neq",
    "crosses_above",
    "crosses_below",
}


class StrategyCompileError(ValueError):
    def __init__(self, message: str, *, details: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.message = str(message)
        self.details = list(details or [])


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _canonical_sha256(payload: Any) -> str:
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _normalize_feature_name(raw: Any) -> str:
    return str(raw or "").strip()


def _normalize_operator(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    mapped = OPERATOR_ALIASES.get(key, key)
    if mapped not in SUPPORTED_OPERATORS:
        raise StrategyCompileError(
            f"Unsupported operator: {raw}",
            details=[{"operator": str(raw), "supported": sorted(SUPPORTED_OPERATORS)}],
        )
    return mapped


def _as_finite_float(raw: Any, *, field_name: str) -> float:
    try:
        value = float(raw)
    except Exception as exc:
        raise StrategyCompileError(f"{field_name} must be a number") from exc
    if not math.isfinite(value):
        raise StrategyCompileError(f"{field_name} must be a finite number")
    return float(value)


def _normalize_condition(raw: Any, *, rule_index: int, condition_index: int) -> Tuple[Dict[str, Any], Set[str]]:
    if not isinstance(raw, dict):
        raise StrategyCompileError(
            "Condition object must be a dict",
            details=[{"rule_index": rule_index, "condition_index": condition_index}],
        )

    lhs_feature = _normalize_feature_name(raw.get("left"))
    if not lhs_feature:
        raise StrategyCompileError(
            "Condition left feature is required",
            details=[{"rule_index": rule_index, "condition_index": condition_index}],
        )
    operator = _normalize_operator(raw.get("operator"))

    rhs = raw.get("right")
    rhs_kind = ""
    rhs_feature = ""
    rhs_value: Optional[float] = None

    if isinstance(rhs, dict):
        rhs_kind = str(rhs.get("kind") or "").strip().lower()
        if rhs_kind == "feature":
            rhs_feature = _normalize_feature_name(rhs.get("feature"))
            if not rhs_feature:
                raise StrategyCompileError(
                    "right.feature is required when right.kind=feature",
                    details=[{"rule_index": rule_index, "condition_index": condition_index}],
                )
        elif rhs_kind == "const":
            rhs_value = _as_finite_float(
                rhs.get("value"),
                field_name=f"rule[{rule_index}].condition[{condition_index}].right.value",
            )
        else:
            raise StrategyCompileError(
                "right.kind must be either 'feature' or 'const'",
                details=[{"rule_index": rule_index, "condition_index": condition_index}],
            )
    else:
        raw_rhs_feature = _normalize_feature_name(raw.get("right_feature"))
        if raw_rhs_feature:
            rhs_kind = "feature"
            rhs_feature = raw_rhs_feature
        else:
            rhs_kind = "const"
            rhs_value = _as_finite_float(
                raw.get("right_value"),
                field_name=f"rule[{rule_index}].condition[{condition_index}].right_value",
            )

    canonical: Dict[str, Any] = {
        "left": lhs_feature,
        "operator": operator,
        "right": (
            {"kind": "feature", "feature": rhs_feature}
            if rhs_kind == "feature"
            else {"kind": "const", "value": float(rhs_value or 0.0)}
        ),
    }
    features = {lhs_feature}
    if rhs_kind == "feature":
        features.add(rhs_feature)
    return canonical, features


def _normalize_rule(
    raw_rule: Any,
    *,
    rule_index: int,
    is_entry: bool,
    max_conditions_per_rule: int,
) -> Tuple[Dict[str, Any], Set[str]]:
    if not isinstance(raw_rule, dict):
        raise StrategyCompileError(
            "Rule object must be a dict",
            details=[{"rule_index": rule_index, "rule_type": "entry" if is_entry else "exit"}],
        )

    logic = str(raw_rule.get("logic") or "and").strip().lower()
    if logic not in RULE_LOGICS:
        raise StrategyCompileError(
            f"Unsupported rule logic: {logic}",
            details=[{"rule_index": rule_index, "allowed_logic": sorted(RULE_LOGICS)}],
        )

    action = "EXIT"
    if is_entry:
        action = str(raw_rule.get("action") or "").strip().upper()
        if action not in ENTRY_ACTIONS:
            raise StrategyCompileError(
                f"Unsupported entry action: {action}",
                details=[{"rule_index": rule_index, "allowed_actions": sorted(ENTRY_ACTIONS)}],
            )

    raw_conditions = raw_rule.get("conditions")
    if not isinstance(raw_conditions, list) or not raw_conditions:
        raise StrategyCompileError(
            "A rule must contain at least one condition",
            details=[{"rule_index": rule_index, "rule_type": "entry" if is_entry else "exit"}],
        )
    if len(raw_conditions) > int(max_conditions_per_rule):
        raise StrategyCompileError(
            "Rule condition limit exceeded",
            details=[
                {
                    "rule_index": rule_index,
                    "rule_type": "entry" if is_entry else "exit",
                    "current": len(raw_conditions),
                    "limit": int(max_conditions_per_rule),
                    "limit_key": "max_strategy_conditions_per_rule",
                }
            ],
        )

    conditions: List[Dict[str, Any]] = []
    used_features: Set[str] = set()
    for condition_index, raw_condition in enumerate(raw_conditions):
        normalized_condition, features = _normalize_condition(
            raw_condition,
            rule_index=rule_index,
            condition_index=condition_index,
        )
        conditions.append(normalized_condition)
        used_features.update(features)

    canonical_rule: Dict[str, Any] = {
        "logic": logic,
        "conditions": conditions,
    }
    if is_entry:
        canonical_rule["action"] = action
    else:
        canonical_rule["action"] = "EXIT"
    return canonical_rule, used_features


def compile_strategy(
    *,
    feature_columns: List[str],
    direction: str,
    entry_rules: List[Dict[str, Any]],
    exit_rules: List[Dict[str, Any]],
    schema_version: int = STRATEGY_SCHEMA_VERSION,
    op_catalog_version: int = STRATEGY_OP_CATALOG_VERSION,
    max_entry_rules: int = 10000,
    max_exit_rules: int = 10000,
    max_conditions_per_rule: int = 10000,
    max_total_conditions: int = 100000,
) -> Dict[str, Any]:
    available_features = {
        _normalize_feature_name(item) for item in list(feature_columns or []) if _normalize_feature_name(item)
    }
    if not available_features:
        raise StrategyCompileError("feature_columns must not be empty")

    direction_norm = str(direction or "").strip().lower()
    if direction_norm not in STRATEGY_DIRECTIONS:
        raise StrategyCompileError(
            f"Unsupported direction: {direction}",
            details=[{"allowed_directions": sorted(STRATEGY_DIRECTIONS)}],
        )

    if not isinstance(entry_rules, list) or not entry_rules:
        raise StrategyCompileError("entry_rules must contain at least one rule")
    if not isinstance(exit_rules, list):
        raise StrategyCompileError("exit_rules must be a list")

    if len(entry_rules) > int(max_entry_rules):
        raise StrategyCompileError(
            "Entry rule limit exceeded",
            details=[
                {
                    "current": len(entry_rules),
                    "limit": int(max_entry_rules),
                    "limit_key": "max_strategy_entry_rules",
                }
            ],
        )
    if len(exit_rules) > int(max_exit_rules):
        raise StrategyCompileError(
            "Exit rule limit exceeded",
            details=[
                {
                    "current": len(exit_rules),
                    "limit": int(max_exit_rules),
                    "limit_key": "max_strategy_exit_rules",
                }
            ],
        )

    canonical_entry: List[Dict[str, Any]] = []
    canonical_exit: List[Dict[str, Any]] = []
    required_features: Set[str] = set()
    total_conditions = 0

    for idx, rule in enumerate(entry_rules):
        normalized, features = _normalize_rule(
            rule,
            rule_index=idx,
            is_entry=True,
            max_conditions_per_rule=int(max_conditions_per_rule),
        )
        if direction_norm == "long_only" and str(normalized.get("action")) != "LONG":
            raise StrategyCompileError("long_only direction accepts LONG entries only")
        if direction_norm == "short_only" and str(normalized.get("action")) != "SHORT":
            raise StrategyCompileError("short_only direction accepts SHORT entries only")
        canonical_entry.append(normalized)
        required_features.update(features)
        total_conditions += len(list(normalized.get("conditions") or []))

    for idx, rule in enumerate(exit_rules):
        normalized, features = _normalize_rule(
            rule,
            rule_index=idx,
            is_entry=False,
            max_conditions_per_rule=int(max_conditions_per_rule),
        )
        canonical_exit.append(normalized)
        required_features.update(features)
        total_conditions += len(list(normalized.get("conditions") or []))

    if total_conditions > int(max_total_conditions):
        raise StrategyCompileError(
            "Total condition limit exceeded",
            details=[
                {
                    "current": int(total_conditions),
                    "limit": int(max_total_conditions),
                    "limit_key": "max_strategy_total_conditions",
                }
            ],
        )

    missing_features = sorted(feature for feature in required_features if feature not in available_features)
    if missing_features:
        raise StrategyCompileError(
            "Strategy uses features outside the feature_set output columns",
            details=[{"missing_features": missing_features}],
        )

    canonical_payload = {
        "direction": direction_norm,
        "entry_rules": canonical_entry,
        "exit_rules": canonical_exit,
    }
    strategy_hash = _canonical_sha256(
        {
            "schema_version": int(schema_version),
            "op_catalog_version": int(op_catalog_version),
            "payload": canonical_payload,
        }
    )
    return {
        "direction": direction_norm,
        "entry_rules": canonical_entry,
        "exit_rules": canonical_exit,
        "required_features": sorted(required_features),
        "canonical_strategy_payload": canonical_payload,
        "canonical_strategy_hash": strategy_hash,
        "schema_version": int(schema_version),
        "op_catalog_version": int(op_catalog_version),
    }


def _as_feature_value(feature_row: Dict[str, Any], key: str) -> float:
    try:
        value = float(feature_row.get(key, 0.0))
        if math.isfinite(value):
            return float(value)
    except Exception:
        pass
    return 0.0


def _evaluate_condition(
    condition: Dict[str, Any],
    *,
    current_row: Dict[str, Any],
    previous_row: Optional[Dict[str, Any]],
) -> bool:
    lhs_key = str(condition.get("left") or "").strip()
    operator = str(condition.get("operator") or "").strip().lower()
    right = condition.get("right") if isinstance(condition.get("right"), dict) else {}
    rhs_kind = str(right.get("kind") or "const").strip().lower()

    lhs_now = _as_feature_value(current_row, lhs_key)
    if rhs_kind == "feature":
        rhs_key = str(right.get("feature") or "").strip()
        rhs_now = _as_feature_value(current_row, rhs_key)
        rhs_prev = _as_feature_value(previous_row or {}, rhs_key)
    else:
        rhs_now = _as_feature_value({"_": right.get("value")}, "_")
        rhs_prev = rhs_now
    lhs_prev = _as_feature_value(previous_row or {}, lhs_key)

    if operator == "lt":
        return bool(lhs_now < rhs_now)
    if operator == "lte":
        return bool(lhs_now <= rhs_now)
    if operator == "gt":
        return bool(lhs_now > rhs_now)
    if operator == "gte":
        return bool(lhs_now >= rhs_now)
    if operator == "eq":
        return bool(lhs_now == rhs_now)
    if operator == "neq":
        return bool(lhs_now != rhs_now)
    if operator == "crosses_above":
        if previous_row is None:
            return False
        return bool(lhs_prev <= rhs_prev and lhs_now > rhs_now)
    if operator == "crosses_below":
        if previous_row is None:
            return False
        return bool(lhs_prev >= rhs_prev and lhs_now < rhs_now)
    return False


def _evaluate_rule(
    rule: Dict[str, Any],
    *,
    current_row: Dict[str, Any],
    previous_row: Optional[Dict[str, Any]],
) -> bool:
    logic = str(rule.get("logic") or "and").strip().lower()
    conditions = list(rule.get("conditions") or [])
    if not conditions:
        return False
    results = [
        _evaluate_condition(condition, current_row=current_row, previous_row=previous_row)
        for condition in conditions
        if isinstance(condition, dict)
    ]
    if not results:
        return False
    if logic == "or":
        return any(results)
    return all(results)


def evaluate_compiled_strategy(
    *,
    compiled_strategy: Dict[str, Any],
    current_row: Dict[str, Any],
    previous_row: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    direction = str(compiled_strategy.get("direction") or "long_short").strip().lower()
    entry_rules = list(compiled_strategy.get("entry_rules") or [])
    exit_rules = list(compiled_strategy.get("exit_rules") or [])

    for idx, rule in enumerate(exit_rules):
        if isinstance(rule, dict) and _evaluate_rule(rule, current_row=current_row, previous_row=previous_row):
            return {
                "action": 0,
                "signal": "EXIT",
                "matched_rule_type": "exit",
                "matched_rule_index": idx,
            }

    for idx, rule in enumerate(entry_rules):
        if not isinstance(rule, dict):
            continue
        if not _evaluate_rule(rule, current_row=current_row, previous_row=previous_row):
            continue
        action_name = str(rule.get("action") or "").strip().upper()
        if action_name == "LONG":
            if direction == "short_only":
                continue
            return {
                "action": 1,
                "signal": "LONG",
                "matched_rule_type": "entry",
                "matched_rule_index": idx,
            }
        if action_name == "SHORT":
            if direction == "long_only":
                continue
            return {
                "action": -1,
                "signal": "SHORT",
                "matched_rule_type": "entry",
                "matched_rule_index": idx,
            }

    return {
        "action": 0,
        "signal": "HOLD",
        "matched_rule_type": None,
        "matched_rule_index": None,
    }
