import hashlib
import json
import math
import re
import time
import zlib
from typing import Any, Dict, List, Optional, Set, Tuple

from services.shared_contracts.indicator_catalog import (
    INDICATOR_CATALOG,
    resolve_indicator_lookback,
    resolve_indicator_output,
    resolve_indicator_params,
)

FEATURE_SCHEMA_VERSION = 1
FEATURE_OP_CATALOG_VERSION = 2

FEATURE_WINDOW_OPS: Set[str] = {"mean", "min", "max", "std", "sum"}
FEATURE_TRANSFORM_OPS: Set[str] = {
    "log",
    "abs",
    "clip",
    "zscore",
    "minmax",
    "lag",
    "diff",
    "pct_change",
}
FEATURE_BINARY_OPS: Set[str] = {"add", "sub", "mul", "div"}
FEATURE_COMPARE_OPS: Set[str] = {"gt", "gte", "lt", "lte", "eq", "neq"}
FEATURE_LOGIC_OPS: Set[str] = {"and", "or", "not"}

FEATURE_NODE_TYPES: Set[str] = {
    "source",
    "const",
    "window_op",
    "transform_op",
    "binary_op",
    "compare_op",
    "logic_op",
    "if_else",
    "output",
}
FEATURE_MODES: Set[str] = {"create", "select"}
FEATURE_TIMEFRAMES: Set[str] = {"5m", "15m", "30m", "1h", "4h"}
FEATURE_SOURCE_FIELDS: Set[str] = {
    "price_open",
    "price_high",
    "price_low",
    "price_close",
    "price_volume",
    "quote_volume",
    "taker_buy_base",
    "taker_buy_quote",
    "trade_count",
    "vwap",
    "price_std",
    "qty_mean",
    "qty_std",
    "qty_p90",
    "qty_p99",
    "max_qty",
    "sell_qty",
    "taker_imbalance",
    "early_buy_qty",
    "early_sell_qty",
    "late_buy_qty",
    "late_sell_qty",
    "large_trade_ratio",
    "first_event_ts",
    "last_event_ts",
    "event_span_ms",
    "has_trade",
    "metrics_sum_open_interest",
    "metrics_sum_open_interest_value",
    "metrics_count_toptrader_long_short_ratio",
    "metrics_sum_toptrader_long_short_ratio",
    "metrics_count_long_short_ratio",
    "metrics_sum_taker_long_short_vol_ratio",
    "mark_price",
    "index_price",
    "premium_price",
    "funding_rate",
}

FEATURE_MARKPRICE_FIELDS: Set[str] = {
    "mark_price",
    "index_price",
    "premium_price",
    "funding_rate",
}

FEATURE_SOURCE_GROUP_ORDER: List[str] = ["aggtrade", "metrics", "markprice"]

DEFAULT_COMPILE_LIMITS: Dict[str, int] = {
    "max_nodes_per_feature": 48,
    "max_total_nodes_per_set": 600,
    "max_graph_depth": 12,
    "max_sources_per_feature": 8,
    "max_window": 2000,
    "compile_timeout_ms": 1500,
}

FEATURE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class FeatureCompileError(ValueError):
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


def feature_source_group_for_field(source_name: str) -> str:
    source = str(source_name or "").strip().lower()
    if source.startswith("metrics_"):
        return "metrics"
    if source in FEATURE_MARKPRICE_FIELDS:
        return "markprice"
    return "aggtrade"


def collect_feature_plan_source_fields(feature_plan_payload: Dict[str, Any]) -> List[str]:
    cards = feature_plan_payload.get("cards") if isinstance(feature_plan_payload, dict) else None
    if not isinstance(cards, list):
        return []

    out: List[str] = []
    seen: Set[str] = set()
    for card in cards:
        if not isinstance(card, dict):
            continue
        nodes = card.get("nodes")
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if str(node.get("type") or "").strip().lower() != "source":
                continue
            source_name = str(node.get("source") or "").strip().lower()
            if not source_name or source_name in seen:
                continue
            seen.add(source_name)
            out.append(source_name)
    return out


def feature_plan_uses_builtin_card(feature_plan_payload: Dict[str, Any]) -> bool:
    cards = feature_plan_payload.get("cards") if isinstance(feature_plan_payload, dict) else None
    if not isinstance(cards, list):
        return False
    for card in cards:
        if isinstance(card, dict) and str(card.get("kind") or "").strip().lower() == "builtin":
            return True
    return False


def collect_required_source_groups_from_compiled_cards(compiled_cards: List[Dict[str, Any]]) -> List[str]:
    groups: Set[str] = set()
    for card in list(compiled_cards or []):
        if not isinstance(card, dict):
            continue
        kind = str(card.get("kind") or "").strip().lower()
        if kind == "builtin":
            builtin_key = str(card.get("builtin_key") or "").strip().lower()
            spec = INDICATOR_CATALOG.get(builtin_key)
            for group in list(spec.get("source_groups") or []) if isinstance(spec, dict) else []:
                groups.add(str(group).strip().lower())
            continue
        nodes = card.get("nodes")
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if str(node.get("type") or "").strip().lower() != "source":
                continue
            groups.add(feature_source_group_for_field(str(node.get("source") or "")))
    return [group for group in FEATURE_SOURCE_GROUP_ORDER if group in groups]


def build_canonical_plan_hash(
    canonical_plan_payload: Dict[str, Any],
    *,
    schema_version: int = FEATURE_SCHEMA_VERSION,
    op_catalog_version: int = FEATURE_OP_CATALOG_VERSION,
) -> str:
    raw = canonical_json_bytes(canonical_plan_payload)
    raw = raw + f"|{int(schema_version)}|{int(op_catalog_version)}".encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def build_compiled_config_hash(compiled_run_config: Dict[str, Any]) -> str:
    return canonical_sha256(compiled_run_config)


def compress_compiled_run_config(compiled_run_config: Dict[str, Any]) -> Tuple[bytes, str]:
    raw = canonical_json_bytes(compiled_run_config)
    return zlib.compress(raw, level=9), "zlib+json"


def decompress_compiled_run_config(raw_bytes: bytes, *, encoding: str) -> Dict[str, Any]:
    enc = str(encoding or "").strip().lower()
    if enc != "zlib+json":
        raise ValueError(f"Unsupported compiled config encoding: {encoding}")

    decoded = zlib.decompress(bytes(raw_bytes))
    payload = json.loads(decoded.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Decoded compiled_run_config must be a dict")
    return payload


def compile_feature_plan(
    *,
    feature_mode: str,
    feature_plan_ui_spec: Dict[str, Any],
    schema_version: int = FEATURE_SCHEMA_VERSION,
    op_catalog_version: int = FEATURE_OP_CATALOG_VERSION,
    limits: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    # The feature plan is timeframe-independent: windows are defined in bars,
    # so the same recipe (e.g. RSI-14) is valid on every timeframe. The timeframe
    # comes from the dataset at run time and is not part of the feature set identity.
    started = time.perf_counter()
    merged_limits = dict(DEFAULT_COMPILE_LIMITS)
    if isinstance(limits, dict):
        for key, value in limits.items():
            if key in merged_limits and value is not None:
                merged_limits[key] = int(value)

    mode = str(feature_mode or "").strip().lower()
    if mode not in FEATURE_MODES:
        raise FeatureCompileError("feature_mode must be create or select")

    if not isinstance(feature_plan_ui_spec, dict):
        raise FeatureCompileError("feature_plan_ui_spec must be a dict")

    cards_raw = feature_plan_ui_spec.get("cards")
    if not isinstance(cards_raw, list) or not cards_raw:
        raise FeatureCompileError("feature_plan_ui_spec.cards must contain at least 1 card")

    compiled_cards: List[Dict[str, Any]] = []
    feature_columns: List[str] = []
    errors: List[Dict[str, Any]] = []
    total_nodes = 0
    max_lookback = 1
    used_modes: Set[str] = set()

    for idx, raw in enumerate(cards_raw):
        _check_compile_timeout(started=started, timeout_ms=merged_limits["compile_timeout_ms"])
        if not isinstance(raw, dict):
            errors.append({"card_index": idx, "error": "Card object must be a dict"})
            continue

        card_mode = str(raw.get("mode") or mode).strip().lower()
        if card_mode not in FEATURE_MODES:
            errors.append(
                {
                    "card_index": idx,
                    "card_id": str(raw.get("card_id") or ""),
                    "error": "Card mode must be create or select",
                }
            )
            continue
        used_modes.add(card_mode)

        try:
            if card_mode == "select":
                compiled = _compile_select_card(raw=raw, card_index=idx)
            else:
                compiled = _compile_create_card(
                    raw=raw,
                    card_index=idx,
                    limits=merged_limits,
                )
        except FeatureCompileError as exc:
            errors.append(
                {
                    "card_index": idx,
                    "card_id": str(raw.get("card_id") or ""),
                    "error": exc.message,
                    "details": exc.details,
                }
            )
            continue

        name = str(compiled["feature_name"])
        if name in feature_columns:
            errors.append(
                {
                    "card_index": idx,
                    "card_id": str(raw.get("card_id") or ""),
                    "error": f"The same feature name is used in more than one card: {name}",
                }
            )
            continue

        feature_columns.append(name)
        total_nodes += int(compiled.get("node_count", 0))
        max_lookback = max(max_lookback, int(compiled.get("lookback_bars", 1)))
        compiled_cards.append(compiled)

    if errors:
        raise FeatureCompileError("Feature compile/validation failed", details=errors)

    if total_nodes > int(merged_limits["max_total_nodes_per_set"]):
        raise FeatureCompileError(
            f"Total node count exceeds the limit: {total_nodes} > {merged_limits['max_total_nodes_per_set']}"
        )

    compiled_cards_sorted = sorted(
        compiled_cards,
        key=lambda x: (str(x.get("feature_name", "")), str(x.get("card_id", ""))),
    )
    feature_columns_sorted = [str(card["feature_name"]) for card in compiled_cards_sorted]
    resolved_mode = "select" if used_modes == {"select"} else "create"

    canonical_plan_payload = {
        "feature_mode": resolved_mode,
        "cards": compiled_cards_sorted,
    }
    canonical_plan_hash = build_canonical_plan_hash(
        canonical_plan_payload,
        schema_version=schema_version,
        op_catalog_version=op_catalog_version,
    )

    _check_compile_timeout(started=started, timeout_ms=merged_limits["compile_timeout_ms"])
    return {
        "feature_mode": resolved_mode,
        "feature_columns": feature_columns_sorted,
        "cards": compiled_cards_sorted,
        "max_lookback_bars": int(max_lookback),
        "canonical_plan_payload": canonical_plan_payload,
        "canonical_plan_hash": canonical_plan_hash,
        "schema_version": int(schema_version),
        "op_catalog_version": int(op_catalog_version),
        "limits": merged_limits,
    }


def _compile_select_card(*, raw: Dict[str, Any], card_index: int) -> Dict[str, Any]:
    builtin_key = str(raw.get("builtin_key") or raw.get("builtin") or "").strip().lower()
    if builtin_key not in INDICATOR_CATALOG:
        allowed = sorted(INDICATOR_CATALOG.keys())
        raise FeatureCompileError(
            f"Unknown built-in in the select card: {builtin_key}. Supported: {allowed}"
        )
    try:
        builtin_params = resolve_indicator_params(builtin_key, raw.get("builtin_params"))
        builtin_output = resolve_indicator_output(builtin_key, raw.get("builtin_output"))
        lookback_bars = resolve_indicator_lookback(builtin_key, builtin_params)
        required_fields = list(INDICATOR_CATALOG[builtin_key].get("required_fields") or [])
    except ValueError as exc:
        raise FeatureCompileError(str(exc)) from exc

    feature_name = str(raw.get("feature_name") or builtin_key).strip()
    _validate_feature_name(feature_name=feature_name)

    card_id = str(raw.get("card_id") or f"card_{card_index+1}").strip() or f"card_{card_index+1}"
    return {
        "card_mode": "select",
        "kind": "builtin",
        "card_id": card_id,
        "feature_name": feature_name,
        "builtin_key": builtin_key,
        "builtin_params": builtin_params,
        "builtin_output": builtin_output,
        "lookback_bars": int(lookback_bars),
        "node_count": 0,
        "graph_depth": 1,
        "source_count": max(1, len(required_fields)),
    }


def _compile_create_card(*, raw: Dict[str, Any], card_index: int, limits: Dict[str, int]) -> Dict[str, Any]:
    nodes_raw = raw.get("nodes")
    if not isinstance(nodes_raw, list) or not nodes_raw:
        raise FeatureCompileError("A nodes list is required in a create card")
    if len(nodes_raw) > int(limits["max_nodes_per_feature"]):
        raise FeatureCompileError(
            f"Card node limit exceeded: {len(nodes_raw)} > {limits['max_nodes_per_feature']}"
        )

    node_map: Dict[str, Dict[str, Any]] = {}
    for idx, node_raw in enumerate(nodes_raw):
        if not isinstance(node_raw, dict):
            raise FeatureCompileError(f"node[{idx}] must be a dict")
        node_id = str(node_raw.get("id") or "").strip()
        if not node_id:
            raise FeatureCompileError(f"node[{idx}].id is required")
        if node_id in node_map:
            raise FeatureCompileError(f"Duplicate node id: {node_id}")

        node_type = str(node_raw.get("type") or "").strip().lower()
        if node_type not in FEATURE_NODE_TYPES:
            raise FeatureCompileError(
                f"node[{idx}] has an invalid type: {node_type} (supported: {sorted(FEATURE_NODE_TYPES)})"
            )

        node = {"id": node_id, "type": node_type}
        if node_type == "source":
            source_name = str(node_raw.get("source") or "").strip().lower()
            if source_name not in FEATURE_SOURCE_FIELDS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid source: {source_name} (supported: {sorted(FEATURE_SOURCE_FIELDS)})"
                )
            node["source"] = source_name
        elif node_type == "const":
            if node_raw.get("value") is None:
                raise FeatureCompileError(f"node[{idx}] const value is required")
            node["value"] = _parse_float(node_raw.get("value"), field_name=f"node[{idx}].value")
        elif node_type == "window_op":
            op = str(node_raw.get("op") or "").strip().lower()
            if op not in FEATURE_WINDOW_OPS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid window op: {op} (supported: {sorted(FEATURE_WINDOW_OPS)})"
                )
            input_node = str(node_raw.get("input") or "").strip()
            if not input_node:
                raise FeatureCompileError(f"node[{idx}] input is required")
            window = _parse_positive_int(node_raw.get("window"), field_name=f"node[{idx}].window")
            if window > int(limits["max_window"]):
                raise FeatureCompileError(
                    f"node[{idx}] window limit exceeded: {window} > {limits['max_window']}"
                )
            node.update({"op": op, "input": input_node, "window": int(window)})
        elif node_type == "transform_op":
            op = str(node_raw.get("op") or "").strip().lower()
            if op not in FEATURE_TRANSFORM_OPS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid transform op: {op} (supported: {sorted(FEATURE_TRANSFORM_OPS)})"
                )
            input_node = str(node_raw.get("input") or "").strip()
            if not input_node:
                raise FeatureCompileError(f"node[{idx}] input is required")
            node.update({"op": op, "input": input_node})

            if op in {"lag", "diff", "pct_change"}:
                periods = _parse_positive_int(node_raw.get("periods"), field_name=f"node[{idx}].periods")
                if periods > int(limits["max_window"]):
                    raise FeatureCompileError(
                        f"node[{idx}] periods limit exceeded: {periods} > {limits['max_window']}"
                    )
                node["periods"] = int(periods)
            if op in {"zscore", "minmax"}:
                window = _parse_positive_int(node_raw.get("window"), field_name=f"node[{idx}].window")
                if window > int(limits["max_window"]):
                    raise FeatureCompileError(
                        f"node[{idx}] window limit exceeded: {window} > {limits['max_window']}"
                    )
                node["window"] = int(window)
            if op == "clip":
                min_value = node_raw.get("min_value")
                max_value = node_raw.get("max_value")
                if min_value is not None:
                    node["min_value"] = _parse_float(min_value, field_name=f"node[{idx}].min_value")
                if max_value is not None:
                    node["max_value"] = _parse_float(max_value, field_name=f"node[{idx}].max_value")
        elif node_type == "binary_op":
            op = str(node_raw.get("op") or "").strip().lower()
            if op not in FEATURE_BINARY_OPS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid binary op: {op} (supported: {sorted(FEATURE_BINARY_OPS)})"
                )
            left = str(node_raw.get("left") or "").strip()
            right = str(node_raw.get("right") or "").strip()
            if not left or not right:
                raise FeatureCompileError(f"node[{idx}] left/right are required")
            node.update({"op": op, "left": left, "right": right})
        elif node_type == "compare_op":
            op = str(node_raw.get("op") or "").strip().lower()
            if op not in FEATURE_COMPARE_OPS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid compare op: {op} (supported: {sorted(FEATURE_COMPARE_OPS)})"
                )
            left = str(node_raw.get("left") or "").strip()
            right = str(node_raw.get("right") or "").strip()
            if not left or not right:
                raise FeatureCompileError(f"node[{idx}] left/right are required")
            node.update({"op": op, "left": left, "right": right})
        elif node_type == "logic_op":
            op = str(node_raw.get("op") or "").strip().lower()
            if op not in FEATURE_LOGIC_OPS:
                raise FeatureCompileError(
                    f"node[{idx}] has an invalid logic op: {op} (supported: {sorted(FEATURE_LOGIC_OPS)})"
                )
            node["op"] = op
            if op == "not":
                input_node = str(node_raw.get("input") or "").strip()
                if not input_node:
                    raise FeatureCompileError(f"node[{idx}] input is required for not")
                node["input"] = input_node
            else:
                left = str(node_raw.get("left") or "").strip()
                right = str(node_raw.get("right") or "").strip()
                if not left or not right:
                    raise FeatureCompileError(f"node[{idx}] left/right are required for and/or")
                node.update({"left": left, "right": right})
        elif node_type == "if_else":
            cond = str(node_raw.get("cond") or "").strip()
            then_input = str(node_raw.get("then") or "").strip()
            else_input = str(node_raw.get("else") or "").strip()
            if not cond or not then_input or not else_input:
                raise FeatureCompileError(f"node[{idx}] cond/then/else are required for if_else")
            node.update({"cond": cond, "then": then_input, "else": else_input})
        elif node_type == "output":
            input_node = str(node_raw.get("input") or "").strip()
            if not input_node:
                raise FeatureCompileError(f"node[{idx}] output input is required")
            node["input"] = input_node

        node_map[node_id] = node

    output_nodes = [node for node in node_map.values() if node["type"] == "output"]
    if len(output_nodes) != 1:
        raise FeatureCompileError("A create card must have exactly 1 output node")
    output_node_id = str(output_nodes[0]["id"])

    for node in node_map.values():
        for dep in _dependency_ids(node):
            if dep not in node_map:
                raise FeatureCompileError(f"Node connection not found: {node['id']} -> {dep}")

    topo_order = _topological_sort(node_map=node_map)
    reachable = _collect_reachable_from_output(node_map=node_map, output_node_id=output_node_id)
    if len(reachable) != len(node_map):
        dangling = sorted(set(node_map.keys()) - reachable)
        raise FeatureCompileError(f"Disconnected node(s): {dangling}")

    source_count = sum(1 for node in node_map.values() if node["type"] == "source")
    operation_count = sum(
        1
        for node in node_map.values()
        if node["type"] in {"window_op", "transform_op", "binary_op", "compare_op", "logic_op", "if_else"}
    )
    if source_count < 1:
        raise FeatureCompileError("A create card must have at least 1 source node")
    if operation_count < 1:
        raise FeatureCompileError(
            "A create card must have at least 1 operation node "
            "(window/transform/binary/compare/logic/if_else)"
        )
    if source_count > int(limits["max_sources_per_feature"]):
        raise FeatureCompileError(
            f"source limit exceeded: {source_count} > {limits['max_sources_per_feature']}"
        )

    depth_cache: Dict[str, int] = {}
    lookback_cache: Dict[str, int] = {}
    graph_depth = _compute_depth(node_map=node_map, node_id=output_node_id, cache=depth_cache)
    lookback_bars = _compute_lookback(node_map=node_map, node_id=output_node_id, cache=lookback_cache)
    if graph_depth > int(limits["max_graph_depth"]):
        raise FeatureCompileError(
            f"graph depth limit exceeded: {graph_depth} > {limits['max_graph_depth']}"
        )

    feature_name_raw = str(raw.get("feature_name") or raw.get("name") or "").strip()
    feature_name = feature_name_raw or f"feature_{card_index+1}"
    _validate_feature_name(feature_name=feature_name)

    canonical_nodes = [_canonicalize_node(node_map[node_id]) for node_id in topo_order]
    card_id = str(raw.get("card_id") or f"card_{card_index+1}").strip() or f"card_{card_index+1}"
    return {
        "card_mode": "create",
        "kind": "graph",
        "card_id": card_id,
        "feature_name": feature_name,
        "nodes": canonical_nodes,
        "output_node_id": output_node_id,
        "node_count": int(len(node_map)),
        "source_count": int(source_count),
        "graph_depth": int(graph_depth),
        "lookback_bars": int(max(1, lookback_bars)),
    }


def _check_compile_timeout(*, started: float, timeout_ms: int):
    elapsed_ms = (time.perf_counter() - float(started)) * 1000.0
    if elapsed_ms > float(timeout_ms):
        raise FeatureCompileError(f"Compile timeout exceeded ({int(elapsed_ms)}ms > {timeout_ms}ms)")


def _parse_positive_int(raw: Any, *, field_name: str) -> int:
    try:
        parsed = int(raw)
    except Exception as exc:
        raise FeatureCompileError(f"{field_name} must be a positive integer") from exc
    if parsed <= 0:
        raise FeatureCompileError(f"{field_name} must be a positive integer")
    return int(parsed)


def _parse_float(raw: Any, *, field_name: str) -> float:
    try:
        parsed = float(raw)
    except Exception as exc:
        raise FeatureCompileError(f"{field_name} must be a number") from exc
    if not math.isfinite(parsed):
        raise FeatureCompileError(f"{field_name} must be a finite number")
    return float(parsed)


def _dependency_ids(node: Dict[str, Any]) -> List[str]:
    node_type = str(node.get("type") or "")
    if node_type in {"window_op", "transform_op", "output"}:
        return [str(node.get("input") or "")]
    if node_type == "binary_op":
        return [str(node.get("left") or ""), str(node.get("right") or "")]
    if node_type == "compare_op":
        return [str(node.get("left") or ""), str(node.get("right") or "")]
    if node_type == "logic_op":
        op = str(node.get("op") or "").strip().lower()
        if op == "not":
            return [str(node.get("input") or "")]
        return [str(node.get("left") or ""), str(node.get("right") or "")]
    if node_type == "if_else":
        return [str(node.get("cond") or ""), str(node.get("then") or ""), str(node.get("else") or "")]
    return []


def _collect_reachable_from_output(*, node_map: Dict[str, Dict[str, Any]], output_node_id: str) -> Set[str]:
    visited: Set[str] = set()
    stack: List[str] = [output_node_id]
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        for dep in _dependency_ids(node_map[current]):
            if dep and dep in node_map and dep not in visited:
                stack.append(dep)
    return visited


def _topological_sort(*, node_map: Dict[str, Dict[str, Any]]) -> List[str]:
    indegree: Dict[str, int] = {node_id: 0 for node_id in node_map.keys()}
    forward: Dict[str, List[str]] = {node_id: [] for node_id in node_map.keys()}
    for node_id, node in node_map.items():
        for dep in _dependency_ids(node):
            indegree[node_id] += 1
            forward[dep].append(node_id)

    queue = sorted([node_id for node_id, degree in indegree.items() if degree == 0])
    ordered: List[str] = []
    while queue:
        current = queue.pop(0)
        ordered.append(current)
        for out in sorted(forward[current]):
            indegree[out] -= 1
            if indegree[out] == 0:
                queue.append(out)
                queue.sort()

    if len(ordered) != len(node_map):
        raise FeatureCompileError("Cycle detected (the graph must be a DAG)")
    return ordered


def _compute_depth(*, node_map: Dict[str, Dict[str, Any]], node_id: str, cache: Dict[str, int]) -> int:
    if node_id in cache:
        return cache[node_id]
    node = node_map[node_id]
    deps = [dep for dep in _dependency_ids(node) if dep]
    if not deps:
        cache[node_id] = 1
        return 1
    depth = 1 + max(_compute_depth(node_map=node_map, node_id=dep, cache=cache) for dep in deps)
    cache[node_id] = int(depth)
    return int(depth)


def _compute_lookback(*, node_map: Dict[str, Dict[str, Any]], node_id: str, cache: Dict[str, int]) -> int:
    if node_id in cache:
        return cache[node_id]

    node = node_map[node_id]
    node_type = str(node.get("type") or "")
    if node_type in {"source", "const"}:
        cache[node_id] = 1
        return 1

    if node_type in {"binary_op", "compare_op"}:
        left = _compute_lookback(node_map=node_map, node_id=str(node["left"]), cache=cache)
        right = _compute_lookback(node_map=node_map, node_id=str(node["right"]), cache=cache)
        cache[node_id] = max(left, right)
        return cache[node_id]

    if node_type == "logic_op":
        op = str(node.get("op") or "").strip().lower()
        if op == "not":
            parent = _compute_lookback(node_map=node_map, node_id=str(node.get("input") or ""), cache=cache)
            cache[node_id] = max(1, parent)
            return cache[node_id]
        left = _compute_lookback(node_map=node_map, node_id=str(node["left"]), cache=cache)
        right = _compute_lookback(node_map=node_map, node_id=str(node["right"]), cache=cache)
        cache[node_id] = max(left, right)
        return cache[node_id]

    if node_type == "if_else":
        cond = _compute_lookback(node_map=node_map, node_id=str(node["cond"]), cache=cache)
        then_branch = _compute_lookback(node_map=node_map, node_id=str(node["then"]), cache=cache)
        else_branch = _compute_lookback(node_map=node_map, node_id=str(node["else"]), cache=cache)
        cache[node_id] = max(cond, then_branch, else_branch)
        return cache[node_id]

    parent = _compute_lookback(node_map=node_map, node_id=str(node.get("input") or ""), cache=cache)
    if node_type == "window_op":
        window = int(node.get("window") or 1)
        cache[node_id] = max(1, parent + max(0, window - 1))
        return cache[node_id]
    if node_type == "transform_op":
        op = str(node.get("op") or "")
        if op in {"lag", "diff", "pct_change"}:
            periods = int(node.get("periods") or 1)
            cache[node_id] = max(1, parent + periods)
            return cache[node_id]
        if op in {"zscore", "minmax"}:
            window = int(node.get("window") or 1)
            cache[node_id] = max(1, parent + max(0, window - 1))
            return cache[node_id]
        cache[node_id] = max(1, parent)
        return cache[node_id]
    if node_type == "output":
        cache[node_id] = max(1, parent)
        return cache[node_id]

    cache[node_id] = 1
    return 1


def _validate_feature_name(*, feature_name: str):
    name = str(feature_name or "").strip()
    if not FEATURE_NAME_PATTERN.fullmatch(name):
        raise FeatureCompileError(
            "Invalid feature name. Regex: ^[A-Za-z_][A-Za-z0-9_]{0,63}$"
        )


def _canonicalize_node(node: Dict[str, Any]) -> Dict[str, Any]:
    node_type = str(node.get("type") or "")
    if node_type == "source":
        return {
            "id": str(node["id"]),
            "type": "source",
            "source": str(node["source"]),
        }
    if node_type == "const":
        return {
            "id": str(node["id"]),
            "type": "const",
            "value": float(node["value"]),
        }
    if node_type == "window_op":
        return {
            "id": str(node["id"]),
            "type": "window_op",
            "op": str(node["op"]),
            "input": str(node["input"]),
            "window": int(node["window"]),
        }
    if node_type == "transform_op":
        out: Dict[str, Any] = {
            "id": str(node["id"]),
            "type": "transform_op",
            "op": str(node["op"]),
            "input": str(node["input"]),
        }
        if node.get("periods") is not None:
            out["periods"] = int(node["periods"])
        if node.get("window") is not None:
            out["window"] = int(node["window"])
        if node.get("min_value") is not None:
            out["min_value"] = float(node["min_value"])
        if node.get("max_value") is not None:
            out["max_value"] = float(node["max_value"])
        return out
    if node_type == "binary_op":
        return {
            "id": str(node["id"]),
            "type": "binary_op",
            "op": str(node["op"]),
            "left": str(node["left"]),
            "right": str(node["right"]),
        }
    if node_type == "compare_op":
        return {
            "id": str(node["id"]),
            "type": "compare_op",
            "op": str(node["op"]),
            "left": str(node["left"]),
            "right": str(node["right"]),
        }
    if node_type == "logic_op":
        out = {
            "id": str(node["id"]),
            "type": "logic_op",
            "op": str(node["op"]),
        }
        if str(node.get("op") or "").strip().lower() == "not":
            out["input"] = str(node["input"])
        else:
            out["left"] = str(node["left"])
            out["right"] = str(node["right"])
        return out
    if node_type == "if_else":
        return {
            "id": str(node["id"]),
            "type": "if_else",
            "cond": str(node["cond"]),
            "then": str(node["then"]),
            "else": str(node["else"]),
        }
    if node_type == "output":
        out = {
            "id": str(node["id"]),
            "type": "output",
            "input": str(node["input"]),
        }
        if node.get("name") is not None:
            out["name"] = str(node["name"])
        return out
    return dict(node)
