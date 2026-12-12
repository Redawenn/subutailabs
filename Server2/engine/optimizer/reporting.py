import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence


def append_jsonl(path: Path, payload: Dict[str, Any]) -> None:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(_json_ready(payload), ensure_ascii=True))
        handle.write("\n")


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        json.dump(_json_ready(payload), handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")


def write_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(_json_ready(row), ensure_ascii=True))
            handle.write("\n")


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_json_ready(v) for v in value]
    if isinstance(value, set):
        return [_json_ready(v) for v in sorted(value, key=lambda x: str(x))]
    if isinstance(value, list):
        return [_json_ready(v) for v in value]
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return None
    if hasattr(value, "item"):
        try:
            return _json_ready(value.item())
        except Exception:
            return str(value)
    return value


def _minmax_norm(values: Sequence[float]) -> List[float]:
    if not values:
        return []
    vmin = min(values)
    vmax = max(values)
    if vmax - vmin <= 1e-12:
        return [1.0 for _ in values]
    return [(float(v) - vmin) / (vmax - vmin) for v in values]


def build_best_models(run_records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    candidates = [r for r in run_records if str(r.get("status")) == "success"]
    if not candidates:
        return []

    mean_vals = [float(r.get("baseline_mean_net_bps_all", 0.0)) for r in candidates]
    worst_vals = [float(r.get("baseline_worst_fold_mean_net_bps_all", float("-inf"))) for r in candidates]
    p1_5_vals = [float(r.get("baseline_p1_5_mean_net_bps_all", 0.0)) for r in candidates]
    trade_vals = [math.log1p(max(0.0, float(r.get("baseline_trade_count", 0.0)))) for r in candidates]

    mean_norm = _minmax_norm(mean_vals)
    worst_norm = _minmax_norm(worst_vals)
    p1_5_norm = _minmax_norm(p1_5_vals)
    trade_norm = _minmax_norm(trade_vals)

    enriched: List[Dict[str, Any]] = []
    for idx, row in enumerate(candidates):
        rank_score = (
            0.50 * mean_norm[idx]
            + 0.25 * worst_norm[idx]
            + 0.15 * p1_5_norm[idx]
            + 0.10 * trade_norm[idx]
        )
        payload = dict(row)
        payload["rank_score"] = float(rank_score)
        payload["rank_components"] = {
            "mean_net_all_norm": float(mean_norm[idx]),
            "worst_fold_norm": float(worst_norm[idx]),
            "p1_5_norm": float(p1_5_norm[idx]),
            "trade_count_log_norm": float(trade_norm[idx]),
        }
        enriched.append(payload)

    enriched.sort(
        key=lambda r: (
            float(r.get("rank_score", float("-inf"))),
            float(r.get("baseline_mean_net_bps_all", float("-inf"))),
            float(r.get("baseline_worst_fold_mean_net_bps_all", float("-inf"))),
            float(r.get("baseline_trade_count", 0.0)),
        ),
        reverse=True,
    )
    for idx, row in enumerate(enriched, start=1):
        row["rank"] = int(idx)
    return enriched


def build_timeframe_subgroup_report(
    run_records: Sequence[Dict[str, Any]],
    best_models: Sequence[Dict[str, Any]],
    pareto_front: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    def _aggregate(rows: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
        counts: Dict[str, Dict[str, int]] = {}
        for row in rows:
            modes = row.get("subgroup_timeframe_modes") or {}
            if not isinstance(modes, dict):
                continue
            for subgroup, mode in modes.items():
                mode_key = str(mode)
                subgroup_counts = counts.setdefault(str(subgroup), {})
                subgroup_counts[mode_key] = int(subgroup_counts.get(mode_key, 0) + 1)
        return counts

    success_rows = [r for r in run_records if str(r.get("status")) == "success"]
    return {
        "success_mode_counts": _aggregate(success_rows),
        "best_mode_counts": _aggregate(best_models),
        "pareto_mode_counts": _aggregate(pareto_front),
        "row_counts": {
            "success_rows": int(len(success_rows)),
            "best_rows": int(len(best_models)),
            "pareto_rows": int(len(pareto_front)),
        },
    }


def build_optimization_history(
    run_records: Sequence[Dict[str, Any]],
    objective_key: str = "baseline_mean_net_bps_all",
) -> List[Dict[str, Any]]:
    """Convergence curve: the primary objective's value across successful trials
    + the best value so far (best-so-far)."""
    history: List[Dict[str, Any]] = []
    best: float = float("-inf")
    for row in run_records:
        if str(row.get("status")) != "success":
            continue
        raw = row.get(objective_key)
        if raw is None:
            continue
        try:
            val = float(raw)
        except Exception:
            continue
        if not math.isfinite(val):
            continue
        best = val if best == float("-inf") else max(best, val)
        history.append(
            {
                "run_index": int(row.get("run_index", 0)),
                "trial_id": (int(row.get("trial_id")) if row.get("trial_id") is not None else None),
                "value": float(val),
                "best_so_far": float(best),
            }
        )
    return history


def build_param_importance(study: Any, objective_names: Sequence[str]) -> Dict[str, Any]:
    """Optuna fANOVA hyperparameter importance (separately for each objective).

    Returns {} if Optuna/sklearn are unavailable or there are not enough trials (defensive)."""
    try:
        import optuna
    except Exception:
        return {}
    out: Dict[str, Any] = {}
    for idx, name in enumerate(objective_names):
        try:
            imp = optuna.importance.get_param_importances(
                study, target=lambda t, i=idx: t.values[i]
            )
            out[str(name)] = {str(k): float(v) for k, v in imp.items()}
        except Exception:
            continue
    return out


def finalize_campaign_outputs(
    *,
    campaign_dir: Path,
    campaign_config: Dict[str, Any],
    run_records: List[Dict[str, Any]],
    pareto_front: List[Dict[str, Any]],
    optimization_history: List[Dict[str, Any]] = None,
    param_importance: Dict[str, Any] = None,
    objective_names: Sequence[str] = None,
) -> Dict[str, Any]:
    best_models = build_best_models(run_records)
    selected_model = dict(best_models[0]) if best_models else None

    rank_by_model_id = {
        str(row.get("model_id")): float(row.get("rank_score", 0.0))
        for row in best_models
        if row.get("model_id")
    }
    for row in run_records:
        row["rank_score"] = float(rank_by_model_id.get(str(row.get("model_id")), 0.0))

    timeframe_report = build_timeframe_subgroup_report(
        run_records=run_records,
        best_models=best_models,
        pareto_front=pareto_front,
    )

    summary = {
        "campaign_id": campaign_config.get("campaign_id"),
        "requested_runs": int((campaign_config.get("optimizer") or {}).get("max_runs") or 0),
        "attempted_runs": int(len(run_records)),
        "total_runs": int(len(run_records)),
        "successful_runs": int(sum(1 for r in run_records if str(r.get("status")) == "success")),
        "failed_runs": int(sum(1 for r in run_records if str(r.get("status")) == "failed")),
        "gate_passed_count": int(sum(1 for r in run_records if bool(r.get("gate_passed", False)))),
        "gate_failed_count": int(
            sum(1 for r in run_records if str(r.get("status")) == "success" and not bool(r.get("gate_passed", False)))
        ),
        "best_model_count": int(len(best_models)),
        "selected_model": selected_model,
        # --- Optuna transparency (P1.2): objective names, importance, convergence ---
        "objective_names": list(objective_names) if objective_names else [],
        "param_importance": dict(param_importance) if param_importance else {},
        "optimization_history": list(optimization_history) if optimization_history else [],
        "notes": [
            "The best model is selected from all successful trials (passing the gate is not required).",
            "rank_score is min-max normalized over the successful trials (campaign selection metric).",
        ],
    }

    write_json(campaign_dir / "campaign_config.json", campaign_config)
    write_jsonl(campaign_dir / "runs.jsonl", run_records)
    write_json(campaign_dir / "best_models.json", {"models": best_models})
    write_json(campaign_dir / "pareto_front.json", {"models": pareto_front})
    write_json(campaign_dir / "timeframe_subgroup_report.json", timeframe_report)
    write_json(campaign_dir / "summary.json", summary)

    return {
        "summary": summary,
        "best_models": best_models,
        "selected_model": selected_model,
        "pareto_front": pareto_front,
        "timeframe_subgroup_report": timeframe_report,
    }
