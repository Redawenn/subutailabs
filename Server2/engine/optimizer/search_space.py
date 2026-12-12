from dataclasses import dataclass
from typing import Dict, List, Sequence, Set, Tuple

TIMEFRAME_MODES: Sequence[str] = (
    "OFF",
    "M5",
    "M10",
    "M15",
    "M5_M10",
    "M5_M15",
    "M10_M15",
    "M5_M10_M15",
)


@dataclass(frozen=True)
class TFSubgroup:
    name: str
    features_by_tf: Dict[str, List[str]]


@dataclass(frozen=True)
class AtomSubgroup:
    name: str
    features: List[str]


TF_SUBGROUPS: Sequence[TFSubgroup] = (
    TFSubgroup("momentum_returns_tf", {"5": ["ret_5m_log"], "10": ["ret_10m_log"], "15": ["ret_15m_log"]}),
    TFSubgroup("momentum_range_pct_tf", {"5": ["range_pct_5m"], "10": ["range_pct_10m"], "15": ["range_pct_15m"]}),
    TFSubgroup("momentum_rv_tf", {"5": ["rv_5m"], "10": ["rv_10m"], "15": ["rv_15m"]}),
    TFSubgroup(
        "momentum_range_expansion_tf",
        {"5": ["range_expansion_ratio"], "10": ["range_expansion_ratio_10m"], "15": ["range_expansion_ratio_15m"]},
    ),
    TFSubgroup(
        "momentum_return_over_range_tf",
        {"5": ["return_over_range"], "10": ["return_over_range_10m"], "15": ["return_over_range_15m"]},
    ),
    TFSubgroup(
        "flow_delta_tf",
        {"5": ["taker_delta_ratio_5m"], "10": ["taker_delta_ratio_10m"], "15": ["taker_delta_ratio_15m"]},
    ),
    TFSubgroup(
        "flow_ratio_tf",
        {"5": ["taker_buy_sell_ratio_5m"], "10": ["taker_buy_sell_ratio_10m"], "15": ["taker_buy_sell_ratio_15m"]},
    ),
    TFSubgroup(
        "flow_tilt_tf",
        {"5": ["bar_flow_tilt_5m"], "10": ["bar_flow_tilt_10m"], "15": ["bar_flow_tilt_15m"]},
    ),
    TFSubgroup(
        "flow_accel_tf",
        {
            "5": ["signed_trade_imbalance_accel"],
            "10": ["signed_trade_imbalance_accel_10m"],
            "15": ["signed_trade_imbalance_accel_15m"],
        },
    ),
    TFSubgroup(
        "micro_trade_vwap_tf",
        {"5": ["trade_vwap_distance_bps"], "10": ["trade_vwap_distance_bps_10m"], "15": ["trade_vwap_distance_bps_15m"]},
    ),
    TFSubgroup(
        "micro_large_trade_tf",
        {"5": ["large_trade_ratio_5m"], "10": ["large_trade_ratio_10m"], "15": ["large_trade_ratio_15m"]},
    ),
    TFSubgroup(
        "micro_volume_concentration_tf",
        {"5": ["volume_concentration_5m"], "10": ["volume_concentration_10m"], "15": ["volume_concentration_15m"]},
    ),
    TFSubgroup(
        "micro_markprice_vol_tf",
        {"5": ["markprice_vol_bps_5m"], "10": ["markprice_vol_bps_10m"], "15": ["markprice_vol_bps_15m"]},
    ),
    TFSubgroup(
        "micro_volume_accel_tf",
        {"5": ["volume_acceleration_5m"], "10": ["volume_acceleration_10m"], "15": ["volume_acceleration_15m"]},
    ),
    TFSubgroup(
        "positioning_oi_change_tf",
        {"5": ["oi_pct_change_5m"], "10": ["oi_pct_change_10m"], "15": ["oi_pct_change_15m"]},
    ),
    TFSubgroup(
        "positioning_oi_value_tf",
        {"5": ["oi_value_change_5m"], "10": ["oi_value_change_10m"], "15": ["oi_value_change_15m"]},
    ),
    TFSubgroup(
        "positioning_price_oi_alignment_tf",
        {"5": ["price_oi_alignment_5m"], "10": ["price_oi_alignment_10m"], "15": ["price_oi_alignment_15m"]},
    ),
    TFSubgroup(
        "positioning_oi_guard_tf",
        {"5": ["oi_staleness_or_jump_flag"], "10": ["oi_staleness_or_jump_flag_10m"], "15": ["oi_staleness_or_jump_flag_15m"]},
    ),
    TFSubgroup(
        "context_vol_regime_tf",
        {"5": ["vol_regime_flag_5m"], "10": ["vol_regime_flag_10m"], "15": ["vol_regime_flag_15m", "vol_regime_flag"]},
    ),
)


ATOM_SUBGROUPS: Sequence[AtomSubgroup] = (
    AtomSubgroup("momentum_returns_30m_atom", ["ret_30m_log"]),
    AtomSubgroup(
        "momentum_bar_shape_atom",
        ["close_pos_in_bar", "wick_skew", "distance_from_session_vwap", "distance_from_session_vwap_10m", "distance_from_session_vwap_15m"],
    ),
    AtomSubgroup("micro_mark_basis_atom", ["mark_basis_bps_last"]),
    AtomSubgroup("positioning_ls_ratio_atom", ["top_trader_account_ls_ratio", "global_account_ls_ratio"]),
    AtomSubgroup("positioning_funding_atom", ["funding_rate_last"]),
    AtomSubgroup("context_time_atom", ["time_of_day_sin", "time_of_day_cos"]),
    AtomSubgroup("context_funding_clock_atom", ["funding_time_proximity"]),
    AtomSubgroup("context_volume_z_atom", ["volume_z_30"]),
)


def _mode_to_timeframes(mode: str) -> Set[str]:
    mode = str(mode or "OFF").upper().strip()
    if mode == "OFF":
        return set()
    return {segment[1:] for segment in mode.split("_") if segment.startswith("M")}


def _normalize_feature_universe(feature_universe: Sequence[str] | None) -> List[str]:
    if not feature_universe:
        raise ValueError("feature_universe is required")
    normalized: List[str] = []
    for item in feature_universe:
        name = str(item or "").strip()
        if name and name not in normalized:
            normalized.append(name)
    if not normalized:
        raise ValueError("feature_universe must not be empty")
    return normalized


def _sanitize_group_name(feature_name: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in str(feature_name))
    cleaned = cleaned.strip("_")
    return cleaned.lower() or "feature"


def _resolve_group_specs(feature_universe: Sequence[str] | None) -> Tuple[List[TFSubgroup], List[AtomSubgroup]]:
    universe = _normalize_feature_universe(feature_universe)
    valid = set(universe)
    tf_specs: List[TFSubgroup] = []
    atom_specs: List[AtomSubgroup] = []
    covered: Set[str] = set()

    for spec in TF_SUBGROUPS:
        filtered: Dict[str, List[str]] = {}
        for tf_key, cols in spec.features_by_tf.items():
            keep = [col for col in cols if col in valid]
            if keep:
                filtered[tf_key] = keep
                covered.update(keep)
        if filtered:
            tf_specs.append(TFSubgroup(name=spec.name, features_by_tf=filtered))

    for spec in ATOM_SUBGROUPS:
        keep = [col for col in spec.features if col in valid]
        if keep:
            atom_specs.append(AtomSubgroup(name=spec.name, features=keep))
            covered.update(keep)

    leftovers = [feature for feature in universe if feature not in covered]
    for index, feature in enumerate(leftovers):
        name = f"custom_{index+1}_{_sanitize_group_name(feature)}"
        atom_specs.append(AtomSubgroup(name=name, features=[feature]))

    return tf_specs, atom_specs


def suggest_subgroup_config(trial, *, feature_universe: Sequence[str] | None = None) -> Dict[str, Dict[str, object]]:
    tf_specs, atom_specs = _resolve_group_specs(feature_universe)
    tf_modes: Dict[str, str] = {}
    atom_enabled: Dict[str, bool] = {}
    for spec in tf_specs:
        tf_modes[spec.name] = str(trial.suggest_categorical(spec.name, list(TIMEFRAME_MODES)))
    for spec in atom_specs:
        atom_enabled[spec.name] = bool(trial.suggest_categorical(spec.name, [True, False]))
    return {
        "timeframe_modes": tf_modes,
        "atom_enabled": atom_enabled,
    }


def build_excluded_features(
    selection: Dict[str, Dict[str, object]],
    *,
    feature_universe: Sequence[str] | None = None,
) -> List[str]:
    universe = _normalize_feature_universe(feature_universe)
    tf_specs, atom_specs = _resolve_group_specs(universe)
    tf_modes: Dict[str, str] = {k: str(v) for k, v in selection.get("timeframe_modes", {}).items()}
    atom_enabled: Dict[str, bool] = {k: bool(v) for k, v in selection.get("atom_enabled", {}).items()}

    excluded: Set[str] = set()
    for spec in tf_specs:
        keep_tfs = _mode_to_timeframes(tf_modes.get(spec.name, "OFF"))
        for tf_key, cols in spec.features_by_tf.items():
            if tf_key not in keep_tfs:
                excluded.update(cols)

    for spec in atom_specs:
        if not atom_enabled.get(spec.name, True):
            excluded.update(spec.features)

    return [c for c in universe if c in excluded]


def summarize_selection(
    selection: Dict[str, Dict[str, object]],
    *,
    feature_universe: Sequence[str] | None = None,
) -> Dict[str, object]:
    tf_specs, atom_specs = _resolve_group_specs(feature_universe)
    tf_modes: Dict[str, str] = {k: str(v) for k, v in selection.get("timeframe_modes", {}).items()}
    atom_enabled: Dict[str, bool] = {k: bool(v) for k, v in selection.get("atom_enabled", {}).items()}

    included: List[str] = []
    excluded: List[str] = []

    for spec in tf_specs:
        mode = tf_modes.get(spec.name, "OFF")
        if mode == "OFF":
            excluded.append(spec.name)
        else:
            included.append(spec.name)

    for spec in atom_specs:
        if atom_enabled.get(spec.name, True):
            included.append(spec.name)
        else:
            excluded.append(spec.name)

    return {
        "subgroup_timeframe_modes": tf_modes,
        "atom_enabled": atom_enabled,
        "included_subgroups": sorted(included),
        "excluded_subgroups": sorted(excluded),
    }


def feature_count_by_timeframe(
    excluded_features: Sequence[str],
    *,
    feature_universe: Sequence[str] | None = None,
) -> Dict[str, int]:
    universe = _normalize_feature_universe(feature_universe)
    excluded = set(excluded_features)
    active = [c for c in universe if c not in excluded]
    m5 = sum(
        1
        for c in active
        if c.endswith("_5m")
        or c in {"trade_vwap_distance_bps", "signed_trade_imbalance_accel", "oi_staleness_or_jump_flag", "range_expansion_ratio", "return_over_range"}
    )
    m10 = sum(1 for c in active if c.endswith("_10m"))
    m15 = sum(1 for c in active if c.endswith("_15m") or c == "vol_regime_flag")
    fallback = max(0, len(active) - (m5 + m10 + m15))
    if fallback > 0:
        m5 += fallback
    return {"m5": int(m5), "m10": int(m10), "m15": int(m15)}
