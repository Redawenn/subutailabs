from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

from .indicator_catalog import indicator_required_fields
from .indicator_registry import evaluate_builtin_indicator


EPS = 1e-9


class FeaturePlanRuntimeError(ValueError):
    pass


def evaluate_feature_plan_frame(
    *,
    base_frame: pd.DataFrame,
    feature_plan_payload: Dict[str, Any],
    feature_columns: List[str],
) -> Tuple[pd.DataFrame, int]:
    if not isinstance(feature_plan_payload, dict):
        raise FeaturePlanRuntimeError("feature_plan_payload must be a dict")

    required_base = ["timestamp", "symbol"]
    missing = [col for col in required_base if col not in base_frame.columns]
    if missing:
        raise FeaturePlanRuntimeError(f"Base frame is missing required columns: {missing}")

    cards = feature_plan_payload.get("cards")
    if not isinstance(cards, list) or not cards:
        raise FeaturePlanRuntimeError("feature_plan.cards must not be empty")

    used_sources = _collect_graph_source_fields(cards)
    missing_sources = sorted([source for source in used_sources if source not in base_frame.columns])
    if missing_sources:
        raise FeaturePlanRuntimeError(f"Source columns are missing from the frame: {missing_sources}")

    builtin_required = _collect_builtin_required_fields(cards)
    missing_builtin_fields = sorted([field for field in builtin_required if field not in base_frame.columns])
    if missing_builtin_fields:
        raise FeaturePlanRuntimeError(
            f"Columns required by builtin features are missing from the frame: {missing_builtin_fields}"
        )

    frame = base_frame.copy()
    frame = frame.sort_values(["timestamp", "symbol"]).reset_index(drop=True)
    numeric_columns = set()
    numeric_columns.update(used_sources)
    numeric_columns.update(builtin_required)
    for col in sorted(numeric_columns):
        if col not in frame.columns:
            continue
        frame[col] = pd.to_numeric(frame[col], errors="coerce")

    outputs: Dict[str, pd.Series] = {}
    max_lookback = 1
    for card in cards:
        if not isinstance(card, dict):
            raise FeaturePlanRuntimeError("feature_plan.cards items must be dicts")
        kind = str(card.get("kind") or "").strip().lower()
        feature_name = str(card.get("feature_name") or "").strip()
        if not feature_name:
            raise FeaturePlanRuntimeError("card.feature_name is required")

        if kind == "builtin":
            outputs[feature_name] = _evaluate_builtin(card=card, frame=frame)
        elif kind == "graph":
            outputs[feature_name] = _evaluate_graph(card=card, frame=frame)
        else:
            raise FeaturePlanRuntimeError(f"Unknown card kind: {kind}")

        lookback = int(card.get("lookback_bars") or 1)
        max_lookback = max(max_lookback, max(1, lookback))

    selected_columns = list(feature_columns or [])
    if not selected_columns:
        selected_columns = [str(card.get("feature_name")) for card in cards]
    for column in selected_columns:
        if column not in outputs:
            raise FeaturePlanRuntimeError(f"Feature output not found: {column}")

    out = frame.loc[:, ["timestamp", "symbol"]].copy()
    for column in selected_columns:
        out[column] = _sanitize_series(outputs[column])

    if max_lookback > 1 and len(out) > 0:
        out.loc[: max_lookback - 2, selected_columns] = np.nan

    values = out[selected_columns].to_numpy(dtype=np.float64, copy=False)
    finite_by_row = np.isfinite(values).any(axis=1)
    if not bool(np.any(finite_by_row)):
        finite_by_col = {name: int(np.isfinite(out[name].to_numpy(dtype=np.float64, copy=False)).sum()) for name in selected_columns}
        raise FeaturePlanRuntimeError(
            "Feature frame is empty: the selected feature columns contain no finite values "
            f"(rows={len(out)}, finite_counts={finite_by_col})"
        )
    out = out.loc[finite_by_row].copy().reset_index(drop=True)
    return out, int(max_lookback)


def _evaluate_builtin(*, card: Dict[str, Any], frame: pd.DataFrame) -> pd.Series:
    builtin_key = str(card.get("builtin_key") or "").strip().lower()
    builtin_params = card.get("builtin_params") if isinstance(card.get("builtin_params"), dict) else {}
    builtin_output = str(card.get("builtin_output") or "").strip().lower() or None
    try:
        return evaluate_builtin_indicator(
            builtin_key=builtin_key,
            builtin_params=dict(builtin_params),
            builtin_output=builtin_output,
            frame=frame,
        )
    except Exception as exc:
        raise FeaturePlanRuntimeError(f"Built-in evaluator failed ({builtin_key}): {exc}") from exc


def _evaluate_graph(*, card: Dict[str, Any], frame: pd.DataFrame) -> pd.Series:
    nodes = card.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise FeaturePlanRuntimeError("graph card nodes must not be empty")

    by_id: Dict[str, pd.Series] = {}
    output_series: pd.Series | None = None
    for node in nodes:
        if not isinstance(node, dict):
            raise FeaturePlanRuntimeError("graph node must be a dict")
        node_id = str(node.get("id") or "")
        node_type = str(node.get("type") or "").strip().lower()
        if not node_id:
            raise FeaturePlanRuntimeError("graph node id is required")

        if node_type == "source":
            source_name = str(node.get("source") or "").strip()
            if source_name not in frame.columns:
                raise FeaturePlanRuntimeError(f"Source column not found: {source_name}")
            by_id[node_id] = pd.to_numeric(frame[source_name], errors="coerce")
            continue

        if node_type == "const":
            value = _parse_const_value(node=node, node_id=node_id)
            by_id[node_id] = pd.Series(
                np.full(len(frame), value, dtype=np.float64),
                index=frame.index,
                dtype=np.float64,
            )
            continue

        if node_type == "window_op":
            parent = _resolve_parent_series(by_id, str(node.get("input") or ""), node_id=node_id)
            window = int(node.get("window") or 1)
            op = str(node.get("op") or "").strip().lower()
            by_id[node_id] = _apply_window_op(parent=parent, op=op, window=window)
            continue

        if node_type == "transform_op":
            parent = _resolve_parent_series(by_id, str(node.get("input") or ""), node_id=node_id)
            by_id[node_id] = _apply_transform_op(parent=parent, node=node)
            continue

        if node_type == "binary_op":
            left = _resolve_parent_series(by_id, str(node.get("left") or ""), node_id=node_id)
            right = _resolve_parent_series(by_id, str(node.get("right") or ""), node_id=node_id)
            op = str(node.get("op") or "").strip().lower()
            by_id[node_id] = _apply_binary_op(left=left, right=right, op=op)
            continue

        if node_type == "compare_op":
            left = _resolve_parent_series(by_id, str(node.get("left") or ""), node_id=node_id)
            right = _resolve_parent_series(by_id, str(node.get("right") or ""), node_id=node_id)
            op = str(node.get("op") or "").strip().lower()
            by_id[node_id] = _apply_compare_op(left=left, right=right, op=op)
            continue

        if node_type == "logic_op":
            op = str(node.get("op") or "").strip().lower()
            if op == "not":
                parent = _resolve_parent_series(by_id, str(node.get("input") or ""), node_id=node_id)
                by_id[node_id] = _apply_logic_op(op=op, parent=parent)
            else:
                left = _resolve_parent_series(by_id, str(node.get("left") or ""), node_id=node_id)
                right = _resolve_parent_series(by_id, str(node.get("right") or ""), node_id=node_id)
                by_id[node_id] = _apply_logic_op(op=op, left=left, right=right)
            continue

        if node_type == "if_else":
            cond = _resolve_parent_series(by_id, str(node.get("cond") or ""), node_id=node_id)
            then_series = _resolve_parent_series(by_id, str(node.get("then") or ""), node_id=node_id)
            else_series = _resolve_parent_series(by_id, str(node.get("else") or ""), node_id=node_id)
            by_id[node_id] = _apply_if_else(cond=cond, then_series=then_series, else_series=else_series)
            continue

        if node_type == "output":
            parent = _resolve_parent_series(by_id, str(node.get("input") or ""), node_id=node_id)
            by_id[node_id] = parent
            output_series = parent
            continue

        raise FeaturePlanRuntimeError(f"Unknown graph node type: {node_type}")

    if output_series is None:
        output_node_id = str(card.get("output_node_id") or "").strip()
        if output_node_id and output_node_id in by_id:
            output_series = by_id[output_node_id]
    if output_series is None:
        raise FeaturePlanRuntimeError("Could not build the graph card output series")
    return output_series


def _collect_graph_source_fields(cards: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    seen = set()
    for card in cards:
        if not isinstance(card, dict):
            continue
        if str(card.get("kind") or "").strip().lower() != "graph":
            continue
        nodes = card.get("nodes")
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if str(node.get("type") or "").strip().lower() != "source":
                continue
            source_name = str(node.get("source") or "").strip()
            if not source_name:
                continue
            if source_name in seen:
                continue
            seen.add(source_name)
            out.append(source_name)
    return out


def _collect_builtin_required_fields(cards: List[Dict[str, Any]]) -> List[str]:
    required: List[str] = []
    seen = set()
    for card in cards:
        if not isinstance(card, dict):
            continue
        if str(card.get("kind") or "").strip().lower() != "builtin":
            continue
        key = str(card.get("builtin_key") or "").strip().lower()
        needed = indicator_required_fields(key)
        for col in needed:
            if col in seen:
                continue
            seen.add(col)
            required.append(col)
    return required


def _resolve_parent_series(by_id: Dict[str, pd.Series], parent_id: str, *, node_id: str) -> pd.Series:
    if parent_id not in by_id:
        raise FeaturePlanRuntimeError(f"Node connection not found: {node_id} -> {parent_id}")
    return by_id[parent_id]


def _apply_window_op(*, parent: pd.Series, op: str, window: int) -> pd.Series:
    rolling = parent.rolling(window=int(window), min_periods=int(window))
    if op == "mean":
        return rolling.mean()
    if op == "min":
        return rolling.min()
    if op == "max":
        return rolling.max()
    if op == "std":
        return rolling.std(ddof=0)
    if op == "sum":
        return rolling.sum()
    raise FeaturePlanRuntimeError(f"Unknown window op: {op}")


def _apply_transform_op(*, parent: pd.Series, node: Dict[str, Any]) -> pd.Series:
    op = str(node.get("op") or "").strip().lower()
    if op == "log":
        safe = parent.where(parent > 0.0, np.nan)
        return np.log(safe.clip(lower=EPS))
    if op == "abs":
        return parent.abs()
    if op == "clip":
        lower = node.get("min_value")
        upper = node.get("max_value")
        return parent.clip(lower=lower, upper=upper)
    if op == "zscore":
        window = int(node.get("window") or 1)
        mean = parent.rolling(window=window, min_periods=window).mean()
        std = parent.rolling(window=window, min_periods=window).std(ddof=0)
        return _safe_divide(numerator=(parent - mean), denominator=std)
    if op == "minmax":
        window = int(node.get("window") or 1)
        roll_min = parent.rolling(window=window, min_periods=window).min()
        roll_max = parent.rolling(window=window, min_periods=window).max()
        return _safe_divide(numerator=(parent - roll_min), denominator=(roll_max - roll_min))
    if op == "lag":
        periods = int(node.get("periods") or 1)
        return parent.shift(periods)
    if op == "diff":
        periods = int(node.get("periods") or 1)
        return parent - parent.shift(periods)
    if op == "pct_change":
        periods = int(node.get("periods") or 1)
        baseline = parent.shift(periods)
        return _safe_divide(numerator=parent, denominator=baseline) - 1.0
    raise FeaturePlanRuntimeError(f"Unknown transform op: {op}")


def _apply_binary_op(*, left: pd.Series, right: pd.Series, op: str) -> pd.Series:
    if op == "add":
        return left + right
    if op == "sub":
        return left - right
    if op == "mul":
        return left * right
    if op == "div":
        return _safe_divide(numerator=left, denominator=right)
    raise FeaturePlanRuntimeError(f"Unknown binary op: {op}")


def _apply_compare_op(*, left: pd.Series, right: pd.Series, op: str) -> pd.Series:
    left_num = pd.to_numeric(left, errors="coerce").astype(np.float64, copy=False)
    right_num = pd.to_numeric(right, errors="coerce").astype(np.float64, copy=False)
    finite = np.isfinite(left_num.to_numpy(dtype=np.float64, copy=False)) & np.isfinite(
        right_num.to_numpy(dtype=np.float64, copy=False)
    )

    mask = np.zeros(len(left_num), dtype=bool)
    if op == "gt":
        mask[finite] = left_num.to_numpy(dtype=np.float64, copy=False)[finite] > right_num.to_numpy(
            dtype=np.float64, copy=False
        )[finite]
    elif op == "gte":
        mask[finite] = left_num.to_numpy(dtype=np.float64, copy=False)[finite] >= right_num.to_numpy(
            dtype=np.float64, copy=False
        )[finite]
    elif op == "lt":
        mask[finite] = left_num.to_numpy(dtype=np.float64, copy=False)[finite] < right_num.to_numpy(
            dtype=np.float64, copy=False
        )[finite]
    elif op == "lte":
        mask[finite] = left_num.to_numpy(dtype=np.float64, copy=False)[finite] <= right_num.to_numpy(
            dtype=np.float64, copy=False
        )[finite]
    elif op == "eq":
        mask[finite] = np.isclose(
            left_num.to_numpy(dtype=np.float64, copy=False)[finite],
            right_num.to_numpy(dtype=np.float64, copy=False)[finite],
            atol=EPS,
            rtol=0.0,
        )
    elif op == "neq":
        mask[finite] = ~np.isclose(
            left_num.to_numpy(dtype=np.float64, copy=False)[finite],
            right_num.to_numpy(dtype=np.float64, copy=False)[finite],
            atol=EPS,
            rtol=0.0,
        )
    else:
        raise FeaturePlanRuntimeError(f"Unknown compare op: {op}")

    return pd.Series(np.where(mask, 1.0, 0.0), index=left_num.index, dtype=np.float64)


def _apply_logic_op(
    *,
    op: str,
    parent: pd.Series | None = None,
    left: pd.Series | None = None,
    right: pd.Series | None = None,
) -> pd.Series:
    if op == "not":
        if parent is None:
            raise FeaturePlanRuntimeError("logic not requires an input")
        parent_num = pd.to_numeric(parent, errors="coerce").astype(np.float64, copy=False)
        parent_arr = parent_num.to_numpy(dtype=np.float64, copy=False)
        finite_parent = np.isfinite(parent_arr)
        parent_mask = finite_parent & (parent_arr > 0.5)
        out_mask = finite_parent & (~parent_mask)
        return pd.Series(np.where(out_mask, 1.0, 0.0), index=parent_num.index, dtype=np.float64)

    if left is None or right is None:
        raise FeaturePlanRuntimeError("logic and/or requires left and right")
    left_num = pd.to_numeric(left, errors="coerce").astype(np.float64, copy=False)
    right_num = pd.to_numeric(right, errors="coerce").astype(np.float64, copy=False)
    left_arr = left_num.to_numpy(dtype=np.float64, copy=False)
    right_arr = right_num.to_numpy(dtype=np.float64, copy=False)
    left_mask = np.isfinite(left_arr) & (left_arr > 0.5)
    right_mask = np.isfinite(right_arr) & (right_arr > 0.5)

    if op == "and":
        out_mask = left_mask & right_mask
    elif op == "or":
        out_mask = left_mask | right_mask
    else:
        raise FeaturePlanRuntimeError(f"Unknown logic op: {op}")
    return pd.Series(np.where(out_mask, 1.0, 0.0), index=left_num.index, dtype=np.float64)


def _apply_if_else(*, cond: pd.Series, then_series: pd.Series, else_series: pd.Series) -> pd.Series:
    cond_num = pd.to_numeric(cond, errors="coerce").astype(np.float64, copy=False)
    then_num = pd.to_numeric(then_series, errors="coerce").astype(np.float64, copy=False)
    else_num = pd.to_numeric(else_series, errors="coerce").astype(np.float64, copy=False)

    cond_arr = cond_num.to_numpy(dtype=np.float64, copy=False)
    then_arr = then_num.to_numpy(dtype=np.float64, copy=False)
    else_arr = else_num.to_numpy(dtype=np.float64, copy=False)
    cond_mask = np.isfinite(cond_arr) & (cond_arr > 0.5)
    out = np.where(cond_mask, then_arr, else_arr)
    return pd.Series(out, index=then_num.index, dtype=np.float64)


def _parse_const_value(*, node: Dict[str, Any], node_id: str) -> float:
    raw = node.get("value")
    if raw is None:
        raise FeaturePlanRuntimeError(f"const node value is missing: {node_id}")
    try:
        parsed = float(raw)
    except Exception as exc:
        raise FeaturePlanRuntimeError(f"const node value must be a number: {node_id}") from exc
    if not np.isfinite(parsed):
        raise FeaturePlanRuntimeError(f"const node value must be finite: {node_id}")
    return float(parsed)


def _sanitize_series(series: pd.Series) -> pd.Series:
    out = pd.to_numeric(series, errors="coerce")
    out = out.astype(np.float64, copy=False)
    out = out.where(np.isfinite(out), np.nan)
    return out


def _safe_divide(*, numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    den = pd.to_numeric(denominator, errors="coerce").astype(np.float64, copy=False)
    safe_den = den.where(np.abs(den) > EPS, np.nan)
    num = pd.to_numeric(numerator, errors="coerce").astype(np.float64, copy=False)
    return num / safe_den
