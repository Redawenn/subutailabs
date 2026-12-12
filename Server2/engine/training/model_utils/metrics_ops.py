from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy.stats import spearmanr

from .model_ops import fit_model, get_best_iteration, predict_model


DEFAULT_ACCEPTANCE_THRESHOLDS: Dict[str, float] = {
    # Primary economic objective (OOF tuned baseline)
    "decision_mean_net_bps_all_min": 0.05,
    # Regime robustness guard (worst fold should not collapse hard)
    "worst_fold_mean_net_bps_all_min": -1.0,
    # Over/under-trading guards
    "decision_trade_rate_min": 0.006,
    "decision_trade_rate_max": 0.20,
    # Data quality guard
    "oof_coverage_min": 0.55,
    # Statistical adequacy guard (absolute + proportional)
    "decision_trade_count_min_abs": 200.0,
    "decision_trade_count_min_frac": 0.003,
}


def compute_regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, Any]:
    diff = y_true - y_pred
    mae = float(np.mean(np.abs(diff)))
    rmse = float(np.sqrt(np.mean(np.square(diff))))
    sign_match = float(np.mean(np.sign(y_true) == np.sign(y_pred)))

    ic_spearman = None
    try:
        coef, _ = spearmanr(y_true, y_pred)
        if np.isfinite(coef):
            ic_spearman = float(coef)
    except Exception:
        ic_spearman = None

    return {
        "mae_bps": mae,
        "rmse_bps": rmse,
        "directional_accuracy": sign_match,
        "ic_spearman": ic_spearman,
    }


def compute_trade_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    est_cost: np.ndarray,
    decision_buffer_bps: float,
) -> Dict[str, Any]:
    predicted_side = np.sign(y_pred)
    expected_net = np.where(y_pred >= 0.0, y_pred - est_cost, -y_pred - est_cost)
    trade_mask = expected_net > float(decision_buffer_bps)
    action = np.where(trade_mask, predicted_side, 0.0)

    realized_net = (action * y_true) - (np.abs(action) * est_cost)
    trade_count = int(np.sum(action != 0.0))
    total_count = int(len(action))

    mean_net_all = float(np.mean(realized_net)) if total_count > 0 else 0.0
    mean_net_trade = float(np.mean(realized_net[action != 0.0])) if trade_count > 0 else 0.0
    hit_rate = float(np.mean(realized_net[action != 0.0] > 0.0)) if trade_count > 0 else 0.0

    return {
        "trade_count": trade_count,
        "trade_rate": float(trade_count / total_count) if total_count > 0 else 0.0,
        "mean_net_bps_all": mean_net_all,
        "mean_net_bps_trade": mean_net_trade,
        "hit_rate": hit_rate,
    }


def build_edge_score_bucket_analysis(
    *,
    edge_score: np.ndarray,
    trade_mask: np.ndarray,
    realized_net_bps: np.ndarray,
    unc_floor_bps: float,
) -> Dict[str, Any]:
    valid = np.isfinite(edge_score) & np.isfinite(realized_net_bps)
    total_rows = int(np.sum(valid))
    if total_rows <= 0:
        empty = {
            "row_count": 0,
            "trade_count": 0,
            "mean_net_bps_all": 0.0,
            "mean_net_bps_trade_only": 0.0,
            "hit_rate_trade_only": 0.0,
        }
        return {
            "score_def": "abs(pred_ret_bps_oof) / max(pred_unc_bps, unc_floor_bps)",
            "unc_floor_bps": float(unc_floor_bps),
            "rows_evaluated": 0,
            "cumulative": {
                "top_1": dict(empty),
                "top_5": dict(empty),
                "top_10": dict(empty),
                "top_20": dict(empty),
            },
            "bands": {
                "p0_1": dict(empty),
                "p1_5": dict(empty),
                "p5_10": dict(empty),
                "p10_20": dict(empty),
                "p20_100": dict(empty),
            },
        }

    valid_idx = np.flatnonzero(valid)
    ordered_local = np.argsort(edge_score[valid_idx])[::-1]
    ordered = valid_idx[ordered_local]

    trade_mask_bool = np.asarray(trade_mask, dtype=bool)

    def _bucket_payload(idx: np.ndarray) -> Dict[str, Any]:
        if idx.size == 0:
            return {
                "row_count": 0,
                "trade_count": 0,
                "mean_net_bps_all": 0.0,
                "mean_net_bps_trade_only": 0.0,
                "hit_rate_trade_only": 0.0,
            }
        bucket_realized = realized_net_bps[idx]
        bucket_trade_mask = trade_mask_bool[idx]
        trade_count = int(np.sum(bucket_trade_mask))
        mean_trade = (
            float(np.mean(bucket_realized[bucket_trade_mask]))
            if trade_count > 0
            else 0.0
        )
        hit_rate = (
            float(np.mean(bucket_realized[bucket_trade_mask] > 0.0))
            if trade_count > 0
            else 0.0
        )
        return {
            "row_count": int(idx.size),
            "trade_count": trade_count,
            "mean_net_bps_all": float(np.mean(bucket_realized)),
            "mean_net_bps_trade_only": mean_trade,
            "hit_rate_trade_only": hit_rate,
        }

    def _cut(pct: float) -> int:
        return int(np.ceil((float(pct) / 100.0) * total_rows))

    cut_1 = _cut(1.0)
    cut_5 = _cut(5.0)
    cut_10 = _cut(10.0)
    cut_20 = _cut(20.0)

    cumulative = {
        "top_1": _bucket_payload(ordered[:cut_1]),
        "top_5": _bucket_payload(ordered[:cut_5]),
        "top_10": _bucket_payload(ordered[:cut_10]),
        "top_20": _bucket_payload(ordered[:cut_20]),
    }

    bands = {
        "p0_1": _bucket_payload(ordered[:cut_1]),
        "p1_5": _bucket_payload(ordered[cut_1:cut_5]),
        "p5_10": _bucket_payload(ordered[cut_5:cut_10]),
        "p10_20": _bucket_payload(ordered[cut_10:cut_20]),
        "p20_100": _bucket_payload(ordered[cut_20:]),
    }

    return {
        "score_def": "abs(pred_ret_bps_oof) / max(pred_unc_bps, unc_floor_bps)",
        "unc_floor_bps": float(unc_floor_bps),
        "rows_evaluated": int(total_rows),
        "cumulative": cumulative,
        "bands": bands,
    }


def compute_worst_fold_mean_net_bps_all_tuned(
    *,
    y_true: np.ndarray,
    pred_ret: np.ndarray,
    pred_unc: np.ndarray,
    est_cost: np.ndarray,
    fold_id: np.ndarray,
    buffer_bps: float,
    min_edge_score: float,
    unc_floor_bps: float,
    eps: float,
) -> Dict[str, Any]:
    valid = (
        np.isfinite(y_true)
        & np.isfinite(pred_ret)
        & np.isfinite(pred_unc)
        & np.isfinite(est_cost)
        & np.isfinite(fold_id)
    )
    if not np.any(valid):
        return {
            "worst_fold_mean_net_bps_all": float("-inf"),
            "fold_metrics": [],
            "rows_evaluated": 0,
            "note": "No valid rows for the aligned worst-fold computation",
        }

    unc_denom = np.maximum(pred_unc, max(float(unc_floor_bps), float(eps)))
    edge_score_abs = np.abs(pred_ret) / np.maximum(unc_denom, float(eps))
    expected_net = np.where(pred_ret >= 0.0, pred_ret - est_cost, -pred_ret - est_cost)
    trade_mask = valid & (expected_net > float(buffer_bps)) & (edge_score_abs >= float(min_edge_score))
    action = np.where(trade_mask, np.sign(pred_ret), 0.0)
    realized_net = (action * y_true) - (np.abs(action) * est_cost)

    fid_all = fold_id.astype(np.int64, copy=False)
    fold_payloads: List[Dict[str, Any]] = []
    for fid in sorted(set(fid_all.tolist())):
        if int(fid) < 1:
            continue
        fold_mask = valid & (fid_all == int(fid))
        fold_rows = int(np.sum(fold_mask))
        if fold_rows <= 0:
            continue
        fold_trade_mask = fold_mask & trade_mask
        fold_trade_count = int(np.sum(fold_trade_mask))
        fold_mean_all = float(np.mean(realized_net[fold_mask]))
        fold_mean_trade = (
            float(np.mean(realized_net[fold_trade_mask]))
            if fold_trade_count > 0
            else 0.0
        )
        fold_hit = (
            float(np.mean(realized_net[fold_trade_mask] > 0.0))
            if fold_trade_count > 0
            else 0.0
        )
        fold_payloads.append(
            {
                "fold": int(fid),
                "rows": int(fold_rows),
                "trade_count": int(fold_trade_count),
                "trade_rate": float(fold_trade_count / fold_rows),
                "mean_net_bps_all": float(fold_mean_all),
                "mean_net_bps_trade_only": float(fold_mean_trade),
                "hit_rate_trade_only": float(fold_hit),
            }
        )

    if not fold_payloads:
        return {
            "worst_fold_mean_net_bps_all": float("-inf"),
            "fold_metrics": [],
            "rows_evaluated": int(np.sum(valid)),
            "note": "No fold metrics were produced for the aligned worst-fold computation",
        }

    worst_fold_mean = min(float(x["mean_net_bps_all"]) for x in fold_payloads)
    return {
        "worst_fold_mean_net_bps_all": float(worst_fold_mean),
        "fold_metrics": fold_payloads,
        "rows_evaluated": int(np.sum(valid)),
        "buffer_bps": float(buffer_bps),
        "min_edge_score": float(min_edge_score),
        "unc_floor_bps": float(max(float(unc_floor_bps), float(eps))),
        "note": "Fold worst metric computed in alignment with the decision_baseline rule",
    }


def _weighted_mean(pairs: List[Tuple[Optional[float], float]]) -> Optional[float]:
    """Weighted average over (value, weight) pairs, skipping Nones. Returns None if all are None."""
    num = 0.0
    den = 0.0
    for value, weight in pairs:
        if value is None:
            continue
        try:
            v = float(value)
            w = float(weight)
        except Exception:
            continue
        if not np.isfinite(v) or w <= 0.0:
            continue
        num += v * w
        den += w
    return float(num / den) if den > 0.0 else None


def _build_oof_vs_train_gap(oof: Dict[str, Any], train: Dict[str, Any]) -> Dict[str, Any]:
    """Overfitting indicator. For error metrics gap = OOF - train (positive => OOF is worse),
    for accuracy metrics gap = train - OOF (positive => train is better). In both directions a
    large positive gap = an overfitting signal."""
    def _g(oof_key: str, train_key: str, higher_is_better: bool) -> Optional[float]:
        o = oof.get(oof_key)
        t = train.get(train_key)
        if o is None or t is None:
            return None
        try:
            of = float(o)
            tf = float(t)
        except Exception:
            return None
        if not (np.isfinite(of) and np.isfinite(tf)):
            return None
        return float(tf - of) if higher_is_better else float(of - tf)

    return {
        "mae_bps": _g("mae_bps", "mae_bps", higher_is_better=False),
        "rmse_bps": _g("rmse_bps", "rmse_bps", higher_is_better=False),
        "directional_accuracy": _g("directional_accuracy", "directional_accuracy", higher_is_better=True),
        "ic_spearman": _g("ic_spearman", "ic_spearman", higher_is_better=True),
    }


def train_oof_and_metrics(
    x: np.ndarray,
    y: np.ndarray,
    sample_weight: np.ndarray,
    est_cost: np.ndarray,
    folds: List[Tuple[np.ndarray, np.ndarray]],
    model_factory: Callable[..., Any],
    decision_buffer_bps: float,
    early_stopping_rounds: int = 0,
    logger: Optional[Any] = None,
    return_fold_artifacts: bool = False,
) -> Tuple[np.ndarray, np.ndarray, List[Dict[str, Any]], Dict[str, Any], Optional[List[Dict[str, Any]]]]:
    oof_pred = np.full(len(y), np.nan, dtype=np.float64)
    fold_id = np.full(len(y), -1, dtype=np.int64)
    fold_metrics: List[Dict[str, Any]] = []
    fold_artifacts: Optional[List[Dict[str, Any]]] = [] if return_fold_artifacts else None
    # Train (in-sample) metrics are collected per fold and combined with a weighted average.
    train_metric_acc: Dict[str, List[Tuple[Optional[float], float]]] = {
        "mae_bps": [],
        "rmse_bps": [],
        "directional_accuracy": [],
        "ic_spearman": [],
    }

    for idx, (train_idx, val_idx) in enumerate(folds, start=1):
        model = model_factory()
        rounds = int(early_stopping_rounds or 0)
        if rounds > 0:
            fit_model(
                model,
                x[train_idx],
                y[train_idx],
                sample_weight[train_idx],
                x_val=x[val_idx],
                y_val=y[val_idx],
                early_stopping_rounds=rounds,
            )
        else:
            fit_model(model, x[train_idx], y[train_idx], sample_weight[train_idx])
        pred_val = predict_model(model, x[val_idx])
        best_iteration = get_best_iteration(model)

        oof_pred[val_idx] = pred_val
        fold_id[val_idx] = idx

        metrics = compute_regression_metrics(y_true=y[val_idx], y_pred=pred_val)
        trade_metrics = compute_trade_metrics(
            y_true=y[val_idx],
            y_pred=pred_val,
            est_cost=est_cost[val_idx],
            decision_buffer_bps=decision_buffer_bps,
        )
        # In-sample (train) prediction: evaluate the same fold model on the train set (for the overfit gap).
        train_metrics = compute_regression_metrics(y_true=y[train_idx], y_pred=predict_model(model, x[train_idx]))
        train_weight = float(len(train_idx))
        for key, acc in train_metric_acc.items():
            acc.append((train_metrics.get(key), train_weight))
        fold_payload = {
            "fold": idx,
            "train_size": int(len(train_idx)),
            "val_size": int(len(val_idx)),
            "best_iteration": (int(best_iteration) if best_iteration is not None else None),
            **metrics,
            **trade_metrics,
            "train_mae_bps": train_metrics.get("mae_bps"),
            "train_rmse_bps": train_metrics.get("rmse_bps"),
            "train_directional_accuracy": train_metrics.get("directional_accuracy"),
            "train_ic_spearman": train_metrics.get("ic_spearman"),
        }
        fold_metrics.append(fold_payload)
        if logger is not None:
            logger.info(f"Fold {idx} completed: {fold_payload}")
        if fold_artifacts is not None:
            fold_artifacts.append(
                {
                    "fold": int(idx),
                    "train_idx": np.asarray(train_idx, dtype=np.int64),
                    "val_idx": np.asarray(val_idx, dtype=np.int64),
                    "model": model,
                    "pred_val": np.asarray(pred_val, dtype=np.float64),
                }
            )

    valid = np.isfinite(oof_pred)
    if not np.any(valid):
        raise ValueError("No OOF predictions were produced")

    overall = compute_regression_metrics(y_true=y[valid], y_pred=oof_pred[valid])
    overall.update(
        compute_trade_metrics(
            y_true=y[valid],
            y_pred=oof_pred[valid],
            est_cost=est_cost[valid],
            decision_buffer_bps=decision_buffer_bps,
        )
    )
    overall["oof_coverage"] = float(np.mean(valid))

    # Train (in-sample) summary + OOF-vs-train gap (overfitting indicator).
    train_overall = {key: _weighted_mean(acc) for key, acc in train_metric_acc.items()}
    overall["train_metrics"] = train_overall
    overall["oof_vs_train_gap"] = _build_oof_vs_train_gap(overall, train_overall)

    return oof_pred, fold_id, fold_metrics, overall, fold_artifacts


def tune_decision_baseline(
    y: np.ndarray,
    pred_ret: np.ndarray,
    pred_unc: np.ndarray,
    est_cost: np.ndarray,
    eps: float,
    unc_floor_bps: float = 1.0,
) -> Dict[str, Any]:
    valid = np.isfinite(y) & np.isfinite(pred_ret) & np.isfinite(pred_unc) & np.isfinite(est_cost)
    if not np.any(valid):
        return {
            "buffer_bps": 1.0,
            "min_edge_score": 0.0,
            "unc_floor_bps": 1.0,
            "note": "No valid OOF rows found, the default threshold was used",
        }

    yv = y[valid]
    prv = pred_ret[valid]
    puv = np.maximum(pred_unc[valid], eps)
    cv = est_cost[valid]
    total = len(yv)
    min_trades = max(5, int(total * 0.003))

    # Buffer optimizer pinned: targets the minimum net edge above cost (1 bps).
    buffer_candidates = [1.0]
    score_candidates = [0.0, 0.5, 1.0, 1.5, 2.0]
    unc_floor_candidates = [0.5, 1.0, 1.5]

    best_payload: Optional[Dict[str, Any]] = None
    for unc_floor in unc_floor_candidates:
        unc_floor_eff = max(float(unc_floor), float(eps))
        for buffer_bps in buffer_candidates:
            for score_thr in score_candidates:
                edge_score_abs = np.abs(prv) / np.maximum(puv, unc_floor_eff)
                expected_net = np.where(prv >= 0.0, prv - cv, -prv - cv)
                trade_mask = (expected_net > buffer_bps) & (edge_score_abs >= score_thr)
                action = np.where(trade_mask, np.sign(prv), 0.0)
                realized_net = (action * yv) - (np.abs(action) * cv)

                trade_count = int(np.sum(action != 0.0))
                if trade_count < min_trades:
                    continue

                mean_net_all = float(np.mean(realized_net))
                mean_net_trade = float(np.mean(realized_net[action != 0.0])) if trade_count > 0 else 0.0
                hit_rate = float(np.mean(realized_net[action != 0.0] > 0.0)) if trade_count > 0 else 0.0

                payload = {
                    "buffer_bps": float(buffer_bps),
                    "min_edge_score": float(score_thr),
                    "unc_floor_bps": float(unc_floor_eff),
                    "trade_count": trade_count,
                    "trade_rate": float(trade_count / total),
                    "mean_net_bps_all": mean_net_all,
                    "mean_net_bps_trade": mean_net_trade,
                    "hit_rate": hit_rate,
                }

                if best_payload is None:
                    best_payload = payload
                    continue

                if payload["mean_net_bps_all"] > best_payload["mean_net_bps_all"]:
                    best_payload = payload
                    continue
                if (
                    payload["mean_net_bps_all"] == best_payload["mean_net_bps_all"]
                    and payload["mean_net_bps_trade"] > best_payload["mean_net_bps_trade"]
                ):
                    best_payload = payload

    if best_payload is None:
        return {
            "buffer_bps": 1.0,
            "min_edge_score": 0.0,
            "unc_floor_bps": float(max(float(unc_floor_bps), float(eps))),
            "note": "Grid search found no suitable trade coverage, the default threshold was used",
            "min_required_trades": min_trades,
            "samples_evaluated": total,
        }

    best_payload["samples_evaluated"] = total
    best_payload["min_required_trades"] = min_trades
    return best_payload


def resolve_decision_buffer_bps(label_config: Dict[str, Any]) -> float:
    try:
        return float(label_config.get("no_trade_buffer_bps", 1.0))
    except Exception:
        return 1.0


def _coerce_optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        fv = float(value)
        if np.isfinite(fv):
            return float(fv)
    except Exception:
        return None
    return None


def resolve_acceptance_thresholds(setup_args: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    thresholds = dict(DEFAULT_ACCEPTANCE_THRESHOLDS)
    if not isinstance(setup_args, dict):
        return thresholds

    for key in list(thresholds.keys()):
        candidate = _coerce_optional_float(setup_args.get(key))
        if candidate is not None:
            thresholds[key] = float(candidate)

    # Clamp to sane bounds for safety.
    thresholds["decision_trade_rate_min"] = max(0.0, float(thresholds["decision_trade_rate_min"]))
    thresholds["decision_trade_rate_max"] = min(1.0, float(thresholds["decision_trade_rate_max"]))
    if thresholds["decision_trade_rate_max"] < thresholds["decision_trade_rate_min"]:
        thresholds["decision_trade_rate_max"] = thresholds["decision_trade_rate_min"]
    thresholds["oof_coverage_min"] = min(1.0, max(0.0, float(thresholds["oof_coverage_min"])))
    thresholds["decision_trade_count_min_abs"] = max(1.0, float(thresholds["decision_trade_count_min_abs"]))
    thresholds["decision_trade_count_min_frac"] = max(0.0, float(thresholds["decision_trade_count_min_frac"]))
    return thresholds


def evaluate_model_acceptance(
    *,
    overall_metrics: Dict[str, Any],
    fold_metrics: List[Dict[str, Any]],
    decision_params: Dict[str, Any],
    sample_count: int,
    thresholds: Optional[Dict[str, float]] = None,
    worst_fold_mean_net_bps_all_override: Optional[float] = None,
) -> Dict[str, Any]:
    th = dict(DEFAULT_ACCEPTANCE_THRESHOLDS if thresholds is None else thresholds)

    decision_mean_net = float(_coerce_optional_float(decision_params.get("mean_net_bps_all")) or 0.0)
    decision_trade_rate = float(_coerce_optional_float(decision_params.get("trade_rate")) or 0.0)
    decision_trade_count = int(_coerce_optional_float(decision_params.get("trade_count")) or 0)
    oof_coverage = float(_coerce_optional_float(overall_metrics.get("oof_coverage")) or 0.0)

    worst_fold_override = _coerce_optional_float(worst_fold_mean_net_bps_all_override)
    if worst_fold_override is not None:
        worst_fold_mean_net = float(worst_fold_override)
        secondary_metric_name = "decision_baseline_fold_metrics.worst_fold_mean_net_bps_all"
    else:
        fold_mean_nets: List[float] = []
        for payload in fold_metrics:
            val = _coerce_optional_float(payload.get("mean_net_bps_all"))
            if val is not None:
                fold_mean_nets.append(float(val))
        worst_fold_mean_net = min(fold_mean_nets) if fold_mean_nets else float("-inf")
        secondary_metric_name = "fold_metrics.worst_fold_mean_net_bps_all"

    min_trade_count_required = max(
        int(float(th["decision_trade_count_min_abs"])),
        int(max(1, sample_count) * float(th["decision_trade_count_min_frac"])),
    )

    checks: List[Dict[str, Any]] = []

    def _check(name: str, value: float, op: str, threshold_value: float):
        if op == ">=":
            passed = bool(value >= threshold_value)
        elif op == "<=":
            passed = bool(value <= threshold_value)
        else:
            raise ValueError(f"Invalid check operator: {op}")
        checks.append(
            {
                "name": name,
                "value": float(value),
                "op": op,
                "threshold": float(threshold_value),
                "passed": bool(passed),
            }
        )

    _check(
        name="decision_mean_net_bps_all",
        value=decision_mean_net,
        op=">=",
        threshold_value=float(th["decision_mean_net_bps_all_min"]),
    )
    _check(
        name="worst_fold_mean_net_bps_all",
        value=worst_fold_mean_net,
        op=">=",
        threshold_value=float(th["worst_fold_mean_net_bps_all_min"]),
    )
    _check(
        name="decision_trade_rate_min",
        value=decision_trade_rate,
        op=">=",
        threshold_value=float(th["decision_trade_rate_min"]),
    )
    _check(
        name="decision_trade_rate_max",
        value=decision_trade_rate,
        op="<=",
        threshold_value=float(th["decision_trade_rate_max"]),
    )
    _check(
        name="oof_coverage",
        value=oof_coverage,
        op=">=",
        threshold_value=float(th["oof_coverage_min"]),
    )
    _check(
        name="decision_trade_count",
        value=float(decision_trade_count),
        op=">=",
        threshold_value=float(min_trade_count_required),
    )

    passed = all(bool(c["passed"]) for c in checks)
    fail_reasons = [str(c["name"]) for c in checks if not bool(c["passed"])]

    return {
        "objective": {
            "name": "economic_oof_gate_v1",
            "primary_metric": "decision_baseline.mean_net_bps_all",
            "secondary_metric": secondary_metric_name,
            "note": "MAE is reported, but model acceptance is decided by the economic gate.",
        },
        "thresholds": th,
        "inputs": {
            "sample_count": int(sample_count),
            "decision_trade_count": int(decision_trade_count),
            "decision_trade_rate": float(decision_trade_rate),
            "decision_mean_net_bps_all": float(decision_mean_net),
            "worst_fold_mean_net_bps_all": float(worst_fold_mean_net),
            "oof_coverage": float(oof_coverage),
            "min_trade_count_required": int(min_trade_count_required),
        },
        "checks": checks,
        "passed": bool(passed),
        "status": "pass" if passed else "fail",
        "fail_reasons": fail_reasons,
    }
