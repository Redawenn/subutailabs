import argparse
import asyncio
import json
import math
import os
import re
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

try:
    from args import DEFAULT_JOB_CONFIG
    from settings import DEFAULT_DATASET_ARTIFACT_ROOT, DEFAULT_USER_ARTIFACT_ROOT
    from market_data_paths import timeframe_to_ms, normalized_parquet_source_dir
    from optimizer.campaign_runner import CampaignRunner
    from training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner
    from training.model_training_runner import ModelTrainingRunner
    from model_inference_runner import ModelInferenceRunner
    from rule_strategy_runner import RuleStrategyRunner
    from decision_runner import DecisionRunner
    from paper_broker_runner import PaperBrokerRunner
    from logging_runtime import get_logger, set_log_level
    from analytics.equity_analysis import compute_equity_analysis
except ModuleNotFoundError:
    from engine.args import DEFAULT_JOB_CONFIG
    from engine.settings import DEFAULT_DATASET_ARTIFACT_ROOT, DEFAULT_USER_ARTIFACT_ROOT
    from engine.market_data_paths import timeframe_to_ms, normalized_parquet_source_dir
    from engine.optimizer.campaign_runner import CampaignRunner
    from engine.training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner
    from engine.training.model_training_runner import ModelTrainingRunner
    from engine.model_inference_runner import ModelInferenceRunner
    from engine.rule_strategy_runner import RuleStrategyRunner
    from engine.decision_runner import DecisionRunner
    from engine.paper_broker_runner import PaperBrokerRunner
    from engine.logging_runtime import get_logger, set_log_level
    from engine.analytics.equity_analysis import compute_equity_analysis


LOG_STAGE_PREFIX = "__SUBUTAI_STAGE__"
FORBIDDEN_PARQUET_COLUMN_RE = re.compile(r"(?i)(path|dir|token|secret|password|api[_-]?key|bearer)")
FORBIDDEN_PARQUET_VALUE_PATTERNS = [
    ("windows_abs_path", re.compile(r"^[A-Za-z]:\\", re.IGNORECASE)),
    ("unix_workspace_path", re.compile(r"^/workspace/")),
    ("unix_home_path", re.compile(r"^/home/")),
    ("unix_users_path", re.compile(r"^/Users/")),
    ("bearer_token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-+/=]+")),
    ("api_key", re.compile(r"(?i)api[_-]?key\s*[:=]\s*[^\s,;]+")),
    ("secret", re.compile(r"(?i)secret\s*[:=]\s*[^\s,;]+")),
    ("password", re.compile(r"(?i)password\s*[:=]\s*[^\s,;]+")),
]
PARQUET_VALUE_SCAN_MAX_ROWS = 5000


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_run_ts() -> str:
    return _utc_now().strftime("%Y%m%dT%H%M%SZ")


def _safe_token(value: str) -> str:
    raw = str(value).strip()
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._")
    return cleaned or "na"


def _resolve_runtime_identity(*, config: Dict[str, Any], fallback_run_id: str) -> Dict[str, str]:
    run_id_env = str(os.getenv("SUBUTAI_RUN_ID") or "").strip()
    user_id_env = str(os.getenv("SUBUTAI_USER_ID") or "").strip()
    run_id_cfg = str(config.get("run_id") or "").strip()
    user_id_cfg = str(config.get("user_id") or "").strip()

    run_id = run_id_env or run_id_cfg or fallback_run_id
    user_id = user_id_env or user_id_cfg or "local"
    return {
        "run_id": run_id,
        "user_id": user_id,
    }


def _validate_date_ddmmyyyy(value: str, field_name: str) -> datetime:
    try:
        return datetime.strptime(str(value).strip(), "%d.%m.%Y").replace(tzinfo=timezone.utc)
    except Exception as exc:
        raise ValueError(f"{field_name} must be in DD.MM.YYYY format") from exc


def _validate_non_overlapping_date_ranges(
    *,
    train_start: datetime,
    train_end: datetime,
    backtest_start: datetime,
    backtest_end: datetime,
):
    # User rule: train and backtest dates must never overlap, and boundary dates must not be shared either.
    latest_start = max(train_start, backtest_start)
    earliest_end = min(train_end, backtest_end)
    if latest_start <= earliest_end:
        raise ValueError(
            "Train and backtest date ranges must not overlap or share a boundary date. "
            "Example: if train=01.04.2026-10.04.2026, the backtest cannot include the 01st or the 10th."
        )


def _load_job_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_JOB_CONFIG or {})
    for section in ("modeltrainer", "decision", "paperbroker"):
        section_cfg = cfg.get(section)
        if not isinstance(section_cfg, dict):
            section_cfg = {}
        cfg[section] = dict(section_cfg)
    return cfg


def _resolve_existing_dataset(
    *,
    dataset_root: Path,
    symbol: str,
    timeframe: str,
    start_date: str,
    end_date: str,
    required_filename: str,
    canonical_plan_hash: str,
    label_spec_hash: str,
) -> Optional[Dict[str, Any]]:
    if not dataset_root.exists() or not dataset_root.is_dir():
        return None

    prefix = f"{symbol}_{timeframe}_{start_date}_to_{end_date}"
    candidates: List[Dict[str, Any]] = []

    for child in dataset_root.iterdir():
        if not child.is_dir():
            continue
        if not child.name.startswith(prefix):
            continue

        required_path = child / required_filename
        if not required_path.exists() or not required_path.is_file():
            continue

        labeled_path = child / f"labeled_{timeframe}.parquet"
        features_path = child / f"features_{timeframe}.parquet"
        run_summary_path = child / "run_summary.json"

        if canonical_plan_hash:
            summary_payload: Dict[str, Any] = {}
            if run_summary_path.exists() and run_summary_path.is_file():
                try:
                    summary_payload = json.loads(run_summary_path.read_text(encoding="utf-8"))
                except Exception:
                    summary_payload = {}
            summary_plan_hash = str(summary_payload.get("canonical_plan_hash") or "").strip()
            if summary_plan_hash != canonical_plan_hash:
                continue
            summary_label_hash = str(summary_payload.get("label_spec_hash") or "").strip()
            if label_spec_hash and summary_label_hash != label_spec_hash:
                continue

        try:
            mtime = required_path.stat().st_mtime
        except Exception:
            mtime = child.stat().st_mtime

        candidates.append(
            {
                "dataset_artifact_dir": str(child.resolve()),
                "dataset_prefix": prefix,
                "dataset_path": str(required_path.resolve()),
                "labeled_dataset_path": str(labeled_path.resolve()) if labeled_path.exists() else "",
                "features_dataset_path": str(features_path.resolve()) if features_path.exists() else "",
                "run_summary_path": str(run_summary_path.resolve()) if run_summary_path.exists() else "",
                "mtime": float(mtime),
            }
        )

    if not candidates:
        return None

    candidates.sort(key=lambda x: x["mtime"], reverse=True)
    selected = dict(candidates[0])
    selected.pop("mtime", None)
    return selected


async def _ensure_dataset(
    *,
    logger,
    dataset_root: Path,
    symbol: str,
    timeframe: str,
    start_date: str,
    end_date: str,
    required_filename: str,
    feature_context: Dict[str, Any],
    artifact_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    canonical_plan_hash = str(feature_context.get("canonical_plan_hash") or "").strip()
    label_spec_hash = str(feature_context.get("label_spec_hash") or "").strip()
    resolved_artifact_dir = Path(artifact_dir).expanduser().resolve() if artifact_dir is not None else None
    if resolved_artifact_dir is not None:
        required_path = (resolved_artifact_dir / required_filename).resolve()
        if required_path.exists() and required_path.is_file():
            dataset_info = {
                "dataset_artifact_dir": str(resolved_artifact_dir),
                "dataset_prefix": f"{symbol}_{timeframe}_{start_date}_to_{end_date}",
                "dataset_path": str(required_path),
                "labeled_dataset_path": "",
                "features_dataset_path": "",
                "run_summary_path": str((resolved_artifact_dir / "run_summary.json").resolve()),
            }
            labeled_candidate = (resolved_artifact_dir / f"labeled_{timeframe}.parquet").resolve()
            if labeled_candidate.exists():
                dataset_info["labeled_dataset_path"] = str(labeled_candidate)
            features_candidate = (resolved_artifact_dir / f"features_{timeframe}.parquet").resolve()
            if features_candidate.exists():
                dataset_info["features_dataset_path"] = str(features_candidate)
            logger.info(
                "Dataset reuse selected (run scope) - "
                f"symbol={symbol}, start_date={start_date}, end_date={end_date}, "
                f"required={required_filename}, dataset_path={dataset_info['dataset_path']}"
            )
            return {
                "source": "reused",
                "dataset": dataset_info,
                "trainpipeline_result": None,
            }

    if resolved_artifact_dir is None:
        existing = _resolve_existing_dataset(
            dataset_root=dataset_root,
            symbol=symbol,
            timeframe=timeframe,
            start_date=start_date,
            end_date=end_date,
            required_filename=required_filename,
            canonical_plan_hash=canonical_plan_hash,
            label_spec_hash=label_spec_hash,
        )
        if existing is not None:
            logger.info(
                "Dataset reuse selected - "
                f"symbol={symbol}, start_date={start_date}, end_date={end_date}, "
                f"required={required_filename}, dataset_path={existing['dataset_path']}"
            )
            return {
                "source": "reused",
                "dataset": existing,
                "trainpipeline_result": None,
            }

    feature_plan = feature_context.get("feature_plan")
    if not isinstance(feature_plan, dict):
        raise ValueError("feature_plan is required and must be a dict in clean migration mode")

    logger.info(
        "Dataset not found, running the pipeline - "
        "runner=FeaturePlanPipelineRunner, "
        f"symbol={symbol}, start_date={start_date}, end_date={end_date}, required={required_filename}"
    )
    runner = FeaturePlanPipelineRunner()
    artifact_profile = "training" if required_filename == f"labeled_{timeframe}.parquet" else "backtest"
    tp_result = await runner.run(
        {
            "symbol": symbol,
            "timeframe": str(feature_context.get("timeframe") or "5m"),
            "resolved_horizon_bars": feature_context.get("resolved_horizon_bars"),
            "start_date": start_date,
            "end_date": end_date,
            "artifact_dir": str(resolved_artifact_dir) if resolved_artifact_dir is not None else "",
            "artifact_profile": artifact_profile,
            "feature_plan": feature_context.get("feature_plan"),
            "feature_columns": list(feature_context.get("feature_columns") or []),
            "canonical_plan_hash": canonical_plan_hash,
            "label_spec": feature_context.get("label_spec"),
            "label_name": str(feature_context.get("label_name") or ""),
            "config_hash": str(feature_context.get("config_hash") or "").strip(),
            "schema_version": int(feature_context.get("schema_version") or 1),
            "op_catalog_version": int(feature_context.get("op_catalog_version") or 1),
        }
    )
    artifact_paths = dict(tp_result.get("artifact_paths") or {})

    required_key_by_file = {
        f"labeled_{timeframe}.parquet": "labeled_parquet",
        f"features_{timeframe}.parquet": "features_parquet",
    }
    required_key = required_key_by_file.get(required_filename, "")
    required_path_raw = str(artifact_paths.get(required_key) or "").strip()
    if not required_key or not required_path_raw:
        raise RuntimeError(f"TrainPipeline did not return the required artifact path: {required_filename}")

    required_path = Path(required_path_raw).resolve()
    if not required_path.exists() or not required_path.is_file():
        raise RuntimeError(f"TrainPipeline required artifact not found: {required_path}")

    dataset_artifact_dir = required_path.parent
    labeled_path = artifact_paths.get("labeled_parquet")
    features_path = artifact_paths.get("features_parquet")
    run_summary_path = artifact_paths.get("run_summary_json")
    dataset_info = {
        "dataset_artifact_dir": str(dataset_artifact_dir.resolve()),
        "dataset_prefix": f"{symbol}_{timeframe}_{start_date}_to_{end_date}",
        "dataset_path": str(required_path),
        "labeled_dataset_path": str(Path(labeled_path).resolve()) if labeled_path else "",
        "features_dataset_path": str(Path(features_path).resolve()) if features_path else "",
        "run_summary_path": str(Path(run_summary_path).resolve()) if run_summary_path else "",
    }

    return {
        "source": "generated",
        "dataset": dataset_info,
        "trainpipeline_result": tp_result,
    }


def _build_modeltrainer_setup(
    dataset_path: str,
    model_cfg: Dict[str, Any],
    decision_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    setup: Dict[str, Any] = {"dataset_path": str(dataset_path)}
    passthrough_keys = [
        "model_name",
        "primary_horizon_bars",
        "n_folds",
        "min_train_bars",
        "purge_bars",
        "embargo_bars",
        "unc_floor_bps",
        "optimizer_enabled",
        "optimizer_max_runs",
        "shap_enabled",
        "feature_columns",
        "canonical_plan_hash",
        "config_hash",
        "schema_version",
        "op_catalog_version",
        "label_objective",
        "label_output_format",
        "label_spec_hash",
    ]
    for key in passthrough_keys:
        value = model_cfg.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        setup[key] = value
    decision_payload = dict(decision_cfg or {})
    for decision_key in ("buffer_bps", "min_edge_score", "unc_floor_bps", "fee_bps", "spread_bps", "slippage_bps"):
        value = decision_payload.get(decision_key)
        if value is None:
            continue
        setup[decision_key] = value
    return setup


def _build_decision_setup(
    *,
    model_artifact_dir: str,
    decision_cfg: Dict[str, Any],
    ev_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    setup: Dict[str, Any] = {"model_artifact_dir": str(model_artifact_dir)}
    passthrough_keys = [
        "input_topic",
        "output_topic",
        "buffer_bps",
        "min_edge_score",
        "min_confidence",
        "unc_floor_bps",
        "fee_bps",
        "spread_bps",
        "slippage_bps",
    ]
    for key in passthrough_keys:
        value = decision_cfg.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        setup[key] = value
    # Classification EV gate parameters (from the label spec; tp_sl/direction). The gate is closed otherwise.
    if isinstance(ev_params, dict):
        for key in ("ev_tp_bps", "ev_sl_bps", "ev_upper_threshold_bps", "ev_lower_threshold_bps"):
            value = ev_params.get(key)
            if value is not None:
                setup[key] = float(value)
    return setup


def _extract_tp_sl_from_label_spec(label_spec: Any) -> Optional[Dict[str, Any]]:
    """Extracts the TP/SL barrier config for the paperbroker when the label spec is
    triple-barrier (long/short_tp_sl_outcome). Otherwise None (barrier mode off)."""
    if not isinstance(label_spec, dict) or not label_spec:
        return None
    try:
        from services.shared_contracts.label_engine import compile_label_spec
        compiled = compile_label_spec(label_spec)
    except Exception:
        return None
    objective = str(compiled.get("objective") or "").strip().lower()
    if objective not in {"long_tp_sl_outcome", "short_tp_sl_outcome"}:
        return None
    canonical = compiled.get("canonical_label_spec") or {}
    take_profit = canonical.get("take_profit") or {}
    stop_loss = canonical.get("stop_loss") or {}
    try:
        tp_value = float(take_profit.get("value"))
        sl_value = float(stop_loss.get("value"))
    except (TypeError, ValueError):
        return None
    if not (tp_value > 0.0 and sl_value > 0.0):
        return None
    return {
        "tp_value": tp_value,
        "sl_value": sl_value,
        "tie_break_policy": str(canonical.get("tie_break_policy") or "conservative_sl_wins"),
        "side": "long" if objective == "long_tp_sl_outcome" else "short",
    }


def _extract_label_ev_params(label_spec: Any) -> Dict[str, Any]:
    """Extracts parameters for the post-cost classification EV gate from the label spec:
    tp_sl -> ev_tp_bps/ev_sl_bps; direction -> ev_upper/lower_threshold_bps (bps).
    Empty dict => the EV gate is disabled for that run (e.g. regression)."""
    if not isinstance(label_spec, dict) or not label_spec:
        return {}
    try:
        from services.shared_contracts.label_engine import compile_label_spec
        compiled = compile_label_spec(label_spec)
    except Exception:
        return {}
    canonical = compiled.get("canonical_label_spec") or {}
    objective = str(compiled.get("objective") or "").strip().lower()
    if objective in {"long_tp_sl_outcome", "short_tp_sl_outcome"}:
        take_profit = canonical.get("take_profit") or {}
        stop_loss = canonical.get("stop_loss") or {}
        try:
            tp_bps = float(take_profit.get("value")) * 10_000.0
            sl_bps = float(stop_loss.get("value")) * 10_000.0
        except (TypeError, ValueError):
            return {}
        if tp_bps > 0.0 and sl_bps > 0.0:
            return {"ev_tp_bps": tp_bps, "ev_sl_bps": sl_bps}
        return {}
    if objective == "direction":
        try:
            upper_bps = float(canonical.get("upper_threshold")) * 10_000.0
            lower_bps = float(canonical.get("lower_threshold")) * 10_000.0
        except (TypeError, ValueError):
            return {}
        return {"ev_upper_threshold_bps": upper_bps, "ev_lower_threshold_bps": lower_bps}
    return {}


def _build_paperbroker_setup(
    *,
    symbol: str,
    timeframe: str,
    backtest_start_dt: datetime,
    backtest_end_dt: datetime,
    paper_cfg: Dict[str, Any],
    tp_sl: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    setup: Dict[str, Any] = {
        "symbol": str(symbol),
        "timeframe": str(timeframe),
        "start_ts": int(backtest_start_dt.timestamp() * 1000),
        "end_ts": int(backtest_end_dt.timestamp() * 1000),
        # Broker replay data = symbol-specific 1m klines OHLCV (normalized).
        # The granularity comes from the data (1m); the run timeframe (5m etc.) is separate.
        "data_dir": str(
            normalized_parquet_source_dir(symbol=str(symbol), source="klines", timeframe="1m")
        ),
    }
    if tp_sl is not None:
        setup["tp_sl"] = dict(tp_sl)
    passthrough_keys = [
        "input_topic",
        "artifact_root",
        "session_id",
        "initial_balance",
        "equity_fraction",
        "leverage",
        "force_close_on_stop",
    ]
    for key in passthrough_keys:
        value = paper_cfg.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        setup[key] = value
    return setup


async def _run_stream_pipeline(
    *,
    logger,
    inference_runner: ModelInferenceRunner,
    decision_runner: DecisionRunner,
    paper_runner: PaperBrokerRunner,
    inference_setup: Dict[str, Any],
) -> Dict[str, Any]:
    pred_queue: asyncio.Queue = asyncio.Queue()
    decision_queue: asyncio.Queue = asyncio.Queue()
    sentinel = object()

    async def _emit_prediction(payload: Dict[str, Any]):
        await pred_queue.put(dict(payload))

    async def _decision_worker() -> Dict[str, Any]:
        try:
            while True:
                payload = await pred_queue.get()
                if payload is sentinel:
                    break
                decision_payload = await decision_runner.process_prediction_payload(
                    dict(payload),
                    source_topic="predictions.replay",
                )
                if decision_payload is not None:
                    await decision_queue.put(dict(decision_payload))
        finally:
            await decision_queue.put(sentinel)
        return decision_runner.get_stats()

    async def _paper_worker() -> Dict[str, Any]:
        try:
            while True:
                payload = await decision_queue.get()
                if payload is sentinel:
                    break
                await paper_runner.process_decision_payload(
                    dict(payload),
                    source_topic="decisions.replay",
                )
        finally:
            await paper_runner.finalize()
        return paper_runner.get_stats()

    decision_task = asyncio.create_task(_decision_worker())
    paper_task = asyncio.create_task(_paper_worker())

    inference_result: Optional[Dict[str, Any]] = None
    inference_error: Optional[Exception] = None
    try:
        setup = dict(inference_setup)
        setup["on_prediction"] = _emit_prediction
        inference_result = await inference_runner.run(setup)
    except Exception as exc:
        inference_error = exc
    finally:
        await pred_queue.put(sentinel)

    if inference_error is not None:
        try:
            await decision_task
        except Exception:
            pass
        try:
            await paper_task
        except Exception:
            pass
        raise inference_error

    try:
        decision_stats = await decision_task
    except Exception:
        if not paper_task.done():
            await decision_queue.put(sentinel)
        try:
            await paper_task
        except Exception:
            pass
        raise

    paper_stats = await paper_task
    logger.info(
        "Streaming pipeline completed - "
        f"inference_predicted={inference_result.get('predicted_count') if isinstance(inference_result, dict) else None}, "
        f"decision_processed={decision_stats.get('processed_count')}, "
        f"paperbroker_processed={paper_stats.get('processed_count')}"
    )

    return {
        "modelinference": dict(inference_result or {}),
        "decision": dict(decision_stats),
        "paperbroker": dict(paper_stats),
    }


def _write_json(path: Path, payload: Dict[str, Any]):
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        json.dump(_json_ready(payload), handle, ensure_ascii=True, indent=2, sort_keys=True)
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
            scalar = value.item()
        except Exception:
            return str(value)
        return _json_ready(scalar)
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    return value


def _emit_stage_marker(*, step: str, message: str, progress_pct: int, event_type: Optional[str] = None):
    payload = {
        "step": str(step).strip().lower(),
        "message": str(message).strip(),
        "progress_pct": int(progress_pct),
    }
    if str(event_type or "").strip():
        payload["event_type"] = str(event_type).strip()
    print(f"{LOG_STAGE_PREFIX}{json.dumps(payload, ensure_ascii=True)}", flush=True)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        raw = float(value)
    except Exception:
        return float(default)
    if math.isfinite(raw):
        return float(raw)
    return float(default)


def _as_optional_float(value: Any) -> Optional[float]:
    try:
        raw = float(value)
    except Exception:
        return None
    if math.isfinite(raw):
        return float(raw)
    return None


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def _build_results_payload(
    summary: Dict[str, Any], equity_metrics: Optional[Dict[str, Any]] = None
) -> Dict[str, Dict[str, Any]]:
    _em = equity_metrics or {}
    modeltrainer = summary.get("modeltrainer") if isinstance(summary.get("modeltrainer"), dict) else {}
    modelinference = summary.get("modelinference") if isinstance(summary.get("modelinference"), dict) else {}
    decision_wrapper = summary.get("decision") if isinstance(summary.get("decision"), dict) else {}
    decision_stats = decision_wrapper.get("stats") if isinstance(decision_wrapper.get("stats"), dict) else {}
    paper_wrapper = summary.get("paperbroker") if isinstance(summary.get("paperbroker"), dict) else {}
    paper_stats = paper_wrapper.get("stats") if isinstance(paper_wrapper.get("stats"), dict) else {}
    paper_perf = paper_stats.get("performance_metrics") if isinstance(paper_stats.get("performance_metrics"), dict) else {}

    model_baseline = (
        modeltrainer.get("decision_baseline") if isinstance(modeltrainer.get("decision_baseline"), dict) else {}
    )
    model_overall_metrics = (
        modeltrainer.get("overall_metrics") if isinstance(modeltrainer.get("overall_metrics"), dict) else {}
    )

    model_summary = {
        "model_id": modeltrainer.get("model_id"),
        "rows_input": _as_int(modeltrainer.get("rows_input"), 0),
        "rows_after_date_filter": _as_int(modeltrainer.get("rows_after_date_filter"), 0),
        "rows_used": _as_int(modeltrainer.get("rows_used"), 0),
        "fold_count": _as_int(modeltrainer.get("fold_count"), 0),
        "selection_status": modeltrainer.get("selection_status"),
        "selection_passed": bool(modeltrainer.get("selection_passed", False)),
        "selection_fail_reasons": list(modeltrainer.get("selection_fail_reasons") or []),
        "decision_baseline": model_baseline,
        "overall_metrics": dict(model_overall_metrics),
    }

    prediction_summary = {
        "model_id": modelinference.get("model_id"),
        "processed_count": _as_int(modelinference.get("processed_count"), 0),
        "predicted_count": _as_int(modelinference.get("predicted_count"), 0),
        "dropped_count": _as_int(modelinference.get("dropped_count"), 0),
        "missing_feature_event_count": _as_int(modelinference.get("missing_feature_event_count"), 0),
    }

    decision_summary = {
        "thresholds_used": {
            "buffer_bps": _as_float(decision_stats.get("buffer_bps_effective_default"), 0.0),
            "min_edge_score": _as_float(decision_stats.get("min_edge_score_effective_default"), 0.0),
            "unc_floor_bps": _as_float(decision_stats.get("unc_floor_bps_effective_default"), 0.0),
        },
        "published_count": _as_int(decision_stats.get("published_count"), 0),
        "dropped_count": _as_int(decision_stats.get("dropped_count"), 0),
        "processed_count": _as_int(decision_stats.get("processed_count"), 0),
        "fee_bps": _as_float(decision_stats.get("fee_bps_effective_default"), 0.0),
        "spread_bps": _as_float(decision_stats.get("spread_bps_effective_default"), 0.0),
        "slippage_bps": _as_float(decision_stats.get("slippage_bps_effective_default"), 0.0),
        "decision_params_source": decision_stats.get("decision_params_source"),
    }

    backtest_summary = {
        "symbol": summary.get("config", {}).get("symbol") if isinstance(summary.get("config"), dict) else None,
        "timeframe": summary.get("config", {}).get("timeframe") if isinstance(summary.get("config"), dict) else None,
        "date_range": {
            "start_date": summary.get("config", {}).get("backtest_start_date")
            if isinstance(summary.get("config"), dict)
            else None,
            "end_date": summary.get("config", {}).get("backtest_end_date")
            if isinstance(summary.get("config"), dict)
            else None,
        },
        "trade_count": _as_int(paper_perf.get("total_trades"), 0),
        "win_rate_pct": _as_float(paper_perf.get("win_rate_pct"), 0.0),
        "avg_net_bps": _as_float(paper_perf.get("avg_net_bps"), 0.0),
        "net_pnl_quote": _as_float(paper_perf.get("net_pnl_quote"), 0.0),
        "gross_pnl_quote": _as_float(paper_perf.get("gross_pnl_quote"), 0.0),
        "cumulative_net_bps": _as_float(paper_perf.get("cumulative_net_bps"), 0.0),
        "max_drawdown_bps": _as_float(paper_perf.get("max_drawdown_bps"), 0.0),
        "long_trades": _as_int(paper_perf.get("long_trades"), 0),
        "short_trades": _as_int(paper_perf.get("short_trades"), 0),
        "win_trades": _as_int(paper_perf.get("win_trades"), 0),
        "loss_trades": _as_int(paper_perf.get("loss_trades"), 0),
        "flat_trades": _as_int(paper_perf.get("flat_trades"), 0),
        "sharpe": _as_optional_float(_em.get("sharpe")),
        "sortino": _as_optional_float(_em.get("sortino")),
        "calmar": _as_optional_float(_em.get("calmar")),
        "avg_gross_bps": _as_float(paper_perf.get("avg_gross_bps"), 0.0),
        "expectancy_bps": _as_float(paper_perf.get("expectancy_bps"), 0.0),
        "avg_win_bps": _as_float(paper_perf.get("avg_win_bps"), 0.0),
        "avg_loss_bps": _as_float(paper_perf.get("avg_loss_bps"), 0.0),
        "profit_factor": _as_optional_float(paper_perf.get("profit_factor")),
        "payoff_ratio": _as_optional_float(paper_perf.get("payoff_ratio")),
        "best_trade_bps": _as_optional_float(paper_perf.get("best_trade_bps")),
        "worst_trade_bps": _as_optional_float(paper_perf.get("worst_trade_bps")),
        "max_consecutive_wins": _as_int(paper_perf.get("max_consecutive_wins"), 0),
        "max_consecutive_losses": _as_int(paper_perf.get("max_consecutive_losses"), 0),
        "exposure_pct": _as_optional_float(paper_perf.get("exposure_pct")),
        "avg_hold_minutes": _as_float(paper_perf.get("avg_hold_minutes"), 0.0),
        "max_drawdown_quote": _as_float(paper_perf.get("max_drawdown_quote"), 0.0),
        "long_ratio": _as_float(paper_perf.get("long_ratio"), 0.0),
        "short_ratio": _as_float(paper_perf.get("short_ratio"), 0.0),
        "flip_count": _as_int(paper_perf.get("flip_count"), 0),
        # --- Benchmark + annualized return (P0.1/P0.2) ---
        "benchmark_return_pct": _as_optional_float(_em.get("benchmark_return_pct")),
        "excess_return_pct": _as_optional_float(_em.get("excess_return_pct")),
        "cagr_pct": _as_optional_float(_em.get("cagr_pct")),
        "ann_return_pct": _as_optional_float(_em.get("ann_return_pct")),
        "ann_volatility_pct": _as_optional_float(_em.get("ann_volatility_pct")),
        # --- Risk metrics (P0.3) ---
        "var_95_bps": _as_optional_float(_em.get("var_95_bps")),
        "cvar_95_bps": _as_optional_float(_em.get("cvar_95_bps")),
        "return_skew": _as_optional_float(_em.get("return_skew")),
        "return_kurtosis": _as_optional_float(_em.get("return_kurtosis")),
        "max_drawdown_duration_days": _as_optional_float(_em.get("max_drawdown_duration_days")),
        "time_underwater_pct": _as_optional_float(_em.get("time_underwater_pct")),
        "recovery_days": _as_optional_float(_em.get("recovery_days")),
        # --- Statistical robustness (P1.1): PSR + Deflated Sharpe ---
        "sharpe_periodic": _as_optional_float(_em.get("sharpe_periodic")),
        "n_returns": _as_int(_em.get("n_returns"), 0) if _em.get("n_returns") is not None else None,
        "psr": _as_optional_float(_em.get("psr")),
        "deflated_sharpe": _as_optional_float(_em.get("deflated_sharpe")),
        "num_trials": _as_int(_em.get("num_trials"), 1) if _em.get("num_trials") is not None else None,
        "risk_window_days": _as_optional_float(_em.get("risk_window_days")),
        "risk_metrics_reliable": bool(_em.get("risk_metrics_reliable")) if _em.get("risk_metrics_reliable") is not None else None,
        "guard_counts": {
            "guarded_count": _as_int(paper_stats.get("guarded_count"), 0),
            "stale_guard_count": _as_int(paper_stats.get("stale_guard_count"), 0),
            "missing_quote_count": _as_int(paper_stats.get("missing_quote_count"), 0),
            "insufficient_quote_count": _as_int(paper_stats.get("insufficient_quote_count"), 0),
            "invalid_fill_guard_count": _as_int(paper_stats.get("invalid_fill_guard_count"), 0),
        },
    }

    broker_summary = {
        "session_id": paper_stats.get("session_id"),
        "fills_count": _as_int(paper_perf.get("fills_count"), 0),
        "open_positions": _as_int(paper_stats.get("open_positions"), 0),
        "dataset_rows": dict(paper_stats.get("dataset_rows") or {}),
        "processed_count": _as_int(paper_stats.get("processed_count"), 0),
        "published_count": _as_int(paper_stats.get("published_count"), 0),
        "dropped_count": _as_int(paper_stats.get("dropped_count"), 0),
    }

    # --- Wallet (balance) summary: from the broker's Wallet accounting ---
    _ws = paper_stats.get("wallet_summary") if isinstance(paper_stats.get("wallet_summary"), dict) else {}
    wallet_summary = {
        "initial_balance": _as_float(_ws.get("initial_balance"), 0.0),
        "final_equity": _as_float(_ws.get("final_equity"), 0.0),
        "final_cash": _as_float(_ws.get("final_cash"), 0.0),
        "peak_equity": _as_float(_ws.get("peak_equity"), 0.0),
        "total_return_pct": _as_float(_ws.get("total_return_pct"), 0.0),
        "return_on_initial_pct": _as_float(_ws.get("return_on_initial_pct"), 0.0),
        "realized_pnl_quote": _as_float(_ws.get("realized_pnl_quote"), 0.0),
        "gross_pnl_quote": _as_float(_ws.get("gross_pnl_quote"), 0.0),
        "total_fees_quote": _as_float(_ws.get("total_fees_quote"), 0.0),
        "max_drawdown_quote": _as_float(_ws.get("max_drawdown_quote"), 0.0),
        "max_drawdown_pct": _as_float(_ws.get("max_drawdown_pct"), 0.0),
        "configured_leverage": _as_float(_ws.get("configured_leverage"), 1.0),
        "equity_fraction": _as_float(_ws.get("equity_fraction"), 0.0),
        "avg_exposure_pct": _as_float(_ws.get("avg_exposure_pct"), 0.0),
        "max_exposure_pct": _as_float(_ws.get("max_exposure_pct"), 0.0),
        "ruin": bool(_ws.get("ruin", False)),
        "ruin_ts": _as_int(_ws.get("ruin_ts"), 0) if _ws.get("ruin_ts") is not None else None,
    }
    # An embedded copy in backtest_summary too, so the frontend can read it from one place.
    backtest_summary["wallet"] = dict(wallet_summary)

    return {
        "model_summary": model_summary,
        "prediction_summary": prediction_summary,
        "decision_summary": decision_summary,
        "backtest_summary": backtest_summary,
        "broker_summary": broker_summary,
        "wallet_summary": wallet_summary,
    }




def _collect_security_checked_parquet_paths(summary: Dict[str, Any]) -> List[Path]:
    parquet_paths: List[Path] = []

    dataset = summary.get("dataset") if isinstance(summary.get("dataset"), dict) else {}
    training = dataset.get("training") if isinstance(dataset.get("training"), dict) else {}
    backtest = dataset.get("backtest") if isinstance(dataset.get("backtest"), dict) else {}

    training_labeled = str(training.get("labeled_dataset_path") or training.get("dataset_path") or "").strip()
    backtest_features = str(backtest.get("features_dataset_path") or backtest.get("dataset_path") or "").strip()
    if training_labeled:
        parquet_paths.append(Path(training_labeled).resolve())
    if backtest_features:
        parquet_paths.append(Path(backtest_features).resolve())

    modeltrainer = summary.get("modeltrainer") if isinstance(summary.get("modeltrainer"), dict) else {}
    model_dir = str(modeltrainer.get("artifact_dir") or "").strip()
    if model_dir:
        parquet_paths.append((Path(model_dir).resolve() / "oof_predictions.parquet").resolve())

    paper_wrapper = summary.get("paperbroker") if isinstance(summary.get("paperbroker"), dict) else {}
    paper_stats = paper_wrapper.get("stats") if isinstance(paper_wrapper.get("stats"), dict) else {}
    session_dir = str(paper_stats.get("session_dir") or "").strip()
    if session_dir:
        session_root = Path(session_dir).resolve()
        parquet_paths.extend(
            [
                (session_root / "fills.parquet").resolve(),
                (session_root / "trades_closed.parquet").resolve(),
                (session_root / "positions_timeline.parquet").resolve(),
                (session_root / "wallet_timeline.parquet").resolve(),
            ]
        )

    deduped: List[Path] = []
    seen = set()
    for path in parquet_paths:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)
    return deduped


def _validate_parquet_security(summary: Dict[str, Any]) -> None:
    for parquet_path in _collect_security_checked_parquet_paths(summary):
        if not parquet_path.exists() or not parquet_path.is_file():
            continue
        frame = pd.read_parquet(parquet_path)

        forbidden_columns = [str(col) for col in frame.columns if FORBIDDEN_PARQUET_COLUMN_RE.search(str(col))]
        if forbidden_columns:
            raise ValueError(
                "Parquet security violation (forbidden column): "
                f"path={parquet_path}, columns={forbidden_columns}"
            )

        for column in frame.columns:
            series = frame[column]
            if not (pd.api.types.is_object_dtype(series.dtype) or pd.api.types.is_string_dtype(series.dtype)):
                continue
            values = series.dropna()
            if values.empty:
                continue
            sampled = values.astype(str).head(PARQUET_VALUE_SCAN_MAX_ROWS)
            if sampled.empty:
                continue
            for pattern_name, pattern in FORBIDDEN_PARQUET_VALUE_PATTERNS:
                matches = sampled.str.contains(pattern, regex=True, na=False)
                if bool(matches.any()):
                    raise ValueError(
                        "Parquet security violation (forbidden value pattern): "
                        f"path={parquet_path}, column={column}, pattern={pattern_name}"
                    )


def _write_v2_result_files(*, summary: Dict[str, Any], run_dir: Path):
    results_dir = (run_dir / "results").resolve()
    results_dir.mkdir(parents=True, exist_ok=True)

    model_summary_path = (results_dir / "model_summary.json").resolve()
    prediction_summary_path = (results_dir / "prediction_summary.json").resolve()
    decision_summary_path = (results_dir / "decision_summary.json").resolve()
    backtest_summary_path = (results_dir / "backtest_summary.json").resolve()
    broker_summary_path = (results_dir / "broker_summary.json").resolve()
    equity_curve_path = (results_dir / "equity_curve.json").resolve()
    wallet_summary_path = (results_dir / "wallet_summary.json").resolve()

    paper_wrapper = summary.get("paperbroker") if isinstance(summary.get("paperbroker"), dict) else {}
    paper_stats = paper_wrapper.get("stats") if isinstance(paper_wrapper.get("stats"), dict) else {}
    # Deflated Sharpe multiple-testing deflation: if the optimizer (Optuna) ran, the number of
    # tried configurations = attempted_runs. Without the optimizer, a single run -> 1 (no deflation).
    mt_summary = summary.get("modeltrainer") if isinstance(summary.get("modeltrainer"), dict) else {}
    dsr_num_trials = _as_int(mt_summary.get("attempted_runs"), 1)
    if dsr_num_trials < 1:
        dsr_num_trials = 1
    equity_analysis = compute_equity_analysis(
        str(paper_stats.get("session_dir") or ""),
        num_trials=dsr_num_trials,
    )
    result_payloads = _build_results_payload(summary, equity_analysis.get("metrics"))
    _write_json(model_summary_path, result_payloads["model_summary"])
    _write_json(prediction_summary_path, result_payloads["prediction_summary"])
    _write_json(decision_summary_path, result_payloads["decision_summary"])
    _write_json(backtest_summary_path, result_payloads["backtest_summary"])
    _write_json(broker_summary_path, result_payloads["broker_summary"])
    _write_json(equity_curve_path, {"version": "v2", "points": equity_analysis.get("points", [])})
    _write_json(wallet_summary_path, result_payloads["wallet_summary"])

    summary["model_summary_path"] = str(model_summary_path)
    summary["prediction_summary_path"] = str(prediction_summary_path)
    summary["decision_summary_path"] = str(decision_summary_path)
    summary["backtest_summary_path"] = str(backtest_summary_path)
    summary["broker_summary_path"] = str(broker_summary_path)
    summary["equity_curve_path"] = str(equity_curve_path)
    summary["wallet_summary_path"] = str(wallet_summary_path)


async def run_once(config: Dict[str, Any], logger) -> Dict[str, Any]:
    run_started = _utc_now()

    run_type = str(config.get("run_type") or "model").strip().lower()
    symbol = str(config.get("symbol") or "").upper().strip()
    timeframe = str(config.get("timeframe") or "5m").strip().lower()
    train_start_date = str(config.get("start_date") or "").strip()
    train_end_date = str(config.get("end_date") or "").strip()
    backtest_start_date = str(config.get("backtest_start_date") or "").strip()
    backtest_end_date = str(config.get("backtest_end_date") or "").strip()
    feature_mode = str(config.get("feature_mode") or "").strip().lower()
    feature_plan = config.get("feature_plan")
    feature_columns = list(config.get("feature_columns") or [])
    resolved_horizon_bars = config.get("resolved_horizon_bars")
    label_spec = config.get("label_spec")
    label_spec_hash = str(config.get("label_spec_hash") or "").strip()
    strategy_payload = config.get("strategy_payload")
    strategy_name = str(config.get("strategy_name") or "").strip()
    strategy_direction = str(config.get("strategy_direction") or "").strip().lower()
    strategy_required_features = list(config.get("strategy_required_features") or [])
    canonical_plan_hash = str(config.get("canonical_plan_hash") or "").strip()
    config_hash = str(config.get("config_hash") or "").strip()
    schema_version = int(config.get("schema_version") or 1)
    op_catalog_version = int(config.get("op_catalog_version") or 1)

    if not symbol:
        raise ValueError("symbol is required")
    if run_type not in {"model", "rule_based"}:
        raise ValueError("run_type must be model or rule_based")
    try:
        timeframe_to_ms(timeframe)
    except ValueError as exc:
        raise ValueError(f"Unsupported timeframe: {timeframe}") from exc
    if not train_start_date or not train_end_date:
        raise ValueError("start_date and end_date are required")
    if not backtest_start_date or not backtest_end_date:
        raise ValueError("backtest_start_date and backtest_end_date are required")
    if feature_mode not in {"create", "select"}:
        raise ValueError("feature_mode must be create/select")
    if not isinstance(feature_plan, dict):
        raise ValueError("feature_plan is required and must be a dict")
    if run_type == "model":
        if not isinstance(label_spec, dict):
            raise ValueError("label_spec is required and must be a dict in clean migration mode")
        if not label_spec_hash:
            raise ValueError("label_spec_hash is required in clean migration mode")
    else:
        if not isinstance(strategy_payload, dict):
            raise ValueError("strategy_payload is required and must be a dict in rule_based mode")
        if not strategy_name:
            strategy_name = "rule_strategy"
        if strategy_direction not in {"long_only", "short_only", "long_short"}:
            raise ValueError("Invalid strategy_direction in rule_based mode")
    if not feature_columns:
        raise ValueError("feature_columns must not be empty")
    if not canonical_plan_hash:
        raise ValueError("canonical_plan_hash is required")

    train_start_dt = _validate_date_ddmmyyyy(train_start_date, "start_date")
    train_end_dt = _validate_date_ddmmyyyy(train_end_date, "end_date")
    backtest_start_dt = _validate_date_ddmmyyyy(backtest_start_date, "backtest_start_date")
    backtest_end_dt = _validate_date_ddmmyyyy(backtest_end_date, "backtest_end_date")

    if not (train_start_dt < train_end_dt):
        raise ValueError("start_date must be earlier than end_date")
    if not (backtest_start_dt < backtest_end_dt):
        raise ValueError("backtest_start_date must be earlier than backtest_end_date")

    _validate_non_overlapping_date_ranges(
        train_start=train_start_dt,
        train_end=train_end_dt,
        backtest_start=backtest_start_dt,
        backtest_end=backtest_end_dt,
    )

    fallback_run_id = (
        f"{_safe_token(symbol)}_"
        f"tr_{_safe_token(train_start_date)}_to_{_safe_token(train_end_date)}_"
        f"bt_{_safe_token(backtest_start_date)}_to_{_safe_token(backtest_end_date)}_"
        f"{_to_run_ts()}"
    )
    runtime_identity = _resolve_runtime_identity(config=config, fallback_run_id=fallback_run_id)
    run_id = str(runtime_identity["run_id"])
    user_id = str(runtime_identity["user_id"])
    safe_run_id = _safe_token(run_id)
    safe_user_id = _safe_token(user_id)

    user_root = Path(DEFAULT_USER_ARTIFACT_ROOT).resolve()
    run_dir = (user_root / safe_user_id / "runs" / safe_run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    used_data_artifact_root = (run_dir / "used_data").resolve()
    model_artifact_root = (run_dir / "models").resolve()
    optimizer_artifact_root = (run_dir / "optimizer").resolve()
    paperbroker_artifact_root = (run_dir / "paperbroker").resolve()
    training_dataset_artifact_dir = (used_data_artifact_root / "training").resolve()
    backtest_dataset_artifact_dir = (used_data_artifact_root / "backtest").resolve()

    summary: Dict[str, Any] = {
        "run_id": run_id,
        "user_id": user_id,
        "started_utc": run_started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "running",
        "run_artifact_dir": str(run_dir),
        "used_data_artifact_root": str(used_data_artifact_root),
        "model_artifact_root": str(model_artifact_root),
        "optimizer_artifact_root": str(optimizer_artifact_root),
        "paperbroker_artifact_root": str(paperbroker_artifact_root),
        "model_summary_path": "",
        "prediction_summary_path": "",
        "decision_summary_path": "",
        "backtest_summary_path": "",
        "broker_summary_path": "",
        "equity_curve_path": "",
        "wallet_summary_path": "",
        "config": {
            "run_type": run_type,
            "symbol": symbol,
            "timeframe": timeframe,
            "start_date": train_start_date,
            "end_date": train_end_date,
            "backtest_start_date": backtest_start_date,
            "backtest_end_date": backtest_end_date,
            "feature_mode": feature_mode,
            "feature_columns": list(feature_columns),
            "canonical_plan_hash": canonical_plan_hash,
            "label_spec_hash": label_spec_hash if run_type == "model" else "",
            "label_objective": str(config.get("label_objective") or "") if run_type == "model" else "",
            "label_output_format": str(config.get("label_output_format") or "") if run_type == "model" else "",
            "config_hash": config_hash,
            "schema_version": int(schema_version),
            "op_catalog_version": int(op_catalog_version),
            "modeltrainer": dict(config.get("modeltrainer") or {}) if run_type == "model" else {},
            "decision": dict(config.get("decision") or {}),
            "paperbroker": dict(config.get("paperbroker") or {}),
            "strategy_name": strategy_name if run_type == "rule_based" else "",
            "strategy_direction": strategy_direction if run_type == "rule_based" else "",
            "strategy_required_features": list(strategy_required_features) if run_type == "rule_based" else [],
        },
        "dataset": {
            "training": None,
            "backtest": None,
        },
        "trainpipeline": {
            "training": None,
            "backtest": None,
        },
        "modeltrainer": None,
        "modelinference": None,
        "decision": None,
        "paperbroker": None,
        "failed_stage": None,
        "error": None,
    }

    dataset_root = Path(DEFAULT_DATASET_ARTIFACT_ROOT).resolve()
    feature_context = {
        "feature_plan": feature_plan,
        "timeframe": timeframe,
        "resolved_horizon_bars": resolved_horizon_bars,
        "feature_columns": list(feature_columns),
        "canonical_plan_hash": canonical_plan_hash,
        "label_spec": dict(label_spec) if isinstance(label_spec, dict) else {},
        "label_spec_hash": label_spec_hash if run_type == "model" else "",
        "label_name": str(config.get("label_name") or "") if run_type == "model" else "",
        "config_hash": config_hash,
        "schema_version": int(schema_version),
        "op_catalog_version": int(op_catalog_version),
    }

    try:
        _emit_stage_marker(
            step="dataset",
            message="Dataset stage started",
            progress_pct=22,
            event_type="dataset_stage_started",
        )
        if run_type == "model":
            _emit_stage_marker(
                step="dataset",
                message="Preparing training dataset",
                progress_pct=25,
                event_type="training_dataset_preparing",
            )
            summary["failed_stage"] = "trainpipeline_training"
            train_dataset = await _ensure_dataset(
                logger=logger,
                dataset_root=dataset_root,
                symbol=symbol,
                timeframe=timeframe,
                start_date=train_start_date,
                end_date=train_end_date,
                required_filename=f"labeled_{timeframe}.parquet",
                feature_context=feature_context,
                artifact_dir=training_dataset_artifact_dir,
            )
            summary["dataset"]["training"] = {
                "source": train_dataset["source"],
                **dict(train_dataset["dataset"]),
            }
            if train_dataset["trainpipeline_result"] is not None:
                summary["trainpipeline"]["training"] = train_dataset["trainpipeline_result"]
            _emit_stage_marker(
                step="dataset",
                message="Training dataset is ready",
                progress_pct=30,
                event_type="training_dataset_ready",
            )
            _emit_stage_marker(
                step="dataset",
                message="Preparing backtest dataset",
                progress_pct=34,
                event_type="backtest_dataset_preparing",
            )

            summary["failed_stage"] = "trainpipeline_backtest"
            backtest_dataset = await _ensure_dataset(
                logger=logger,
                dataset_root=dataset_root,
                symbol=symbol,
                timeframe=timeframe,
                start_date=backtest_start_date,
                end_date=backtest_end_date,
                required_filename=f"features_{timeframe}.parquet",
                feature_context=feature_context,
                artifact_dir=backtest_dataset_artifact_dir,
            )
            summary["dataset"]["backtest"] = {
                "source": backtest_dataset["source"],
                **dict(backtest_dataset["dataset"]),
            }
            if backtest_dataset["trainpipeline_result"] is not None:
                summary["trainpipeline"]["backtest"] = backtest_dataset["trainpipeline_result"]
            _emit_stage_marker(
                step="dataset",
                message="Backtest dataset is ready",
                progress_pct=38,
                event_type="backtest_dataset_ready",
            )
            _emit_stage_marker(
                step="dataset",
                message="Dataset stage completed",
                progress_pct=40,
                event_type="dataset_stage_completed",
            )

            _emit_stage_marker(
                step="training",
                message="Model training started",
                progress_pct=45,
                event_type="model_training_started",
            )
            summary["failed_stage"] = "modeltrainer"

            training_labeled_path = str(train_dataset["dataset"].get("labeled_dataset_path") or "").strip()
            if not training_labeled_path:
                training_labeled_path = str(train_dataset["dataset"].get("dataset_path") or "").strip()
            if not training_labeled_path:
                raise RuntimeError("Training dataset path not found")

            model_cfg = dict(config.get("modeltrainer") or {})
            decision_cfg = dict(config.get("decision") or {})
            model_cfg["feature_columns"] = list(feature_columns)
            model_cfg["canonical_plan_hash"] = canonical_plan_hash
            model_cfg["config_hash"] = config_hash
            model_cfg["schema_version"] = int(schema_version)
            model_cfg["op_catalog_version"] = int(op_catalog_version)
            model_setup = _build_modeltrainer_setup(
                dataset_path=training_labeled_path,
                model_cfg=model_cfg,
                decision_cfg=decision_cfg,
            )
            model_setup["model_artifact_root"] = str(model_artifact_root)
            model_setup["optimizer_artifact_root"] = str(optimizer_artifact_root)
            if isinstance(summary.get("config"), dict):
                summary["config"].setdefault("modeltrainer", {})
                if isinstance(summary["config"]["modeltrainer"], dict):
                    summary["config"]["modeltrainer"]["model_artifact_root"] = str(model_artifact_root)
                    summary["config"]["modeltrainer"]["optimizer_artifact_root"] = str(optimizer_artifact_root)

            model_runner = ModelTrainingRunner()
            if bool(model_setup.get("optimizer_enabled", False)):
                logger.info("Starting model campaign (optimizer_enabled=true)")
                async def _emit_campaign_trial_event(payload: Dict[str, Any]) -> None:
                    raw_step = str(payload.get("step") or "training").strip().lower()
                    step = raw_step if raw_step in {"dataset", "training", "backtest"} else "training"
                    raw_progress = payload.get("progress_pct")
                    try:
                        progress_pct = int(raw_progress)
                    except Exception:
                        progress_pct = 52
                    progress_pct = max(0, min(100, progress_pct))
                    message = str(payload.get("message") or "").strip() or "Campaign trial update"
                    event_type = str(payload.get("event_type") or "").strip() or "optimizer_trial_update"
                    _emit_stage_marker(
                        step=step,
                        message=message,
                        progress_pct=progress_pct,
                        event_type=event_type,
                    )

                campaign_runner = CampaignRunner(
                    training_runner=model_runner,
                    logger=logger,
                    on_trial_event=_emit_campaign_trial_event,
                )
                mt_result = await campaign_runner.run(model_setup)
            else:
                logger.info("Starting model training")
                mt_result = await model_runner.run(model_setup)

            summary["modeltrainer"] = mt_result
            _emit_stage_marker(
                step="training",
                message="Model training completed",
                progress_pct=60,
                event_type="model_training_completed",
            )

            summary["failed_stage"] = "modelinference"

            model_artifact_dir = str(mt_result.get("artifact_dir") or "").strip()
            if not model_artifact_dir:
                raise RuntimeError("ModelTrainer did not return an artifact_dir")

            backtest_features_path = str(backtest_dataset["dataset"].get("features_dataset_path") or "").strip()
            if not backtest_features_path:
                backtest_features_path = str(backtest_dataset["dataset"].get("dataset_path") or "").strip()
            if not backtest_features_path:
                raise RuntimeError("Backtest features dataset path not found")

            summary["failed_stage"] = "decision_setup"

            decision_setup = _build_decision_setup(
                model_artifact_dir=model_artifact_dir,
                decision_cfg=decision_cfg,
                ev_params=_extract_label_ev_params(config.get("label_spec")),
            )
            decision_runner = DecisionRunner()
            decision_setup_result = await decision_runner.configure(decision_setup)
            summary["decision"] = {
                "setup": decision_setup_result,
                "stats": None,
            }

            summary["failed_stage"] = "paperbroker_setup"

            paper_cfg = dict(config.get("paperbroker") or {})
            paper_cfg["artifact_root"] = str(paperbroker_artifact_root)
            if isinstance(summary.get("config"), dict):
                summary["config"].setdefault("paperbroker", {})
                if isinstance(summary["config"]["paperbroker"], dict):
                    summary["config"]["paperbroker"]["artifact_root"] = str(paperbroker_artifact_root)
            paper_setup = _build_paperbroker_setup(
                symbol=symbol,
                timeframe=timeframe,
                backtest_start_dt=backtest_start_dt,
                backtest_end_dt=backtest_end_dt,
                paper_cfg=paper_cfg,
                tp_sl=_extract_tp_sl_from_label_spec(config.get("label_spec")),
            )
            paper_runner = PaperBrokerRunner()
            paper_setup_result = await paper_runner.configure(paper_setup)
            summary["paperbroker"] = {
                "setup": paper_setup_result,
                "stats": None,
            }

            _emit_stage_marker(
                step="backtest",
                message="Model testing started",
                progress_pct=70,
                event_type="model_testing_started",
            )
            _emit_stage_marker(
                step="backtest",
                message="Generating decision signals",
                progress_pct=74,
                event_type="decision_signals_generating",
            )
            _emit_stage_marker(
                step="backtest",
                message="Backtest is running",
                progress_pct=78,
                event_type="backtest_running",
            )
            summary["failed_stage"] = "stream_pipeline"

            pipeline_result = await _run_stream_pipeline(
                logger=logger,
                inference_runner=ModelInferenceRunner(),
                decision_runner=decision_runner,
                paper_runner=paper_runner,
                inference_setup={
                    "model_artifact_dir": model_artifact_dir,
                    "features_parquet_path": backtest_features_path,
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "start_date": backtest_start_date,
                    "end_date": backtest_end_date,
                },
            )

            summary["modelinference"] = dict(pipeline_result.get("modelinference") or {})
            if summary.get("decision") is None:
                summary["decision"] = {}
            summary["decision"]["stats"] = dict(pipeline_result.get("decision") or {})
            if summary.get("paperbroker") is None:
                summary["paperbroker"] = {}
            summary["paperbroker"]["stats"] = dict(pipeline_result.get("paperbroker") or {})
            _emit_stage_marker(
                step="backtest",
                message="Model testing completed",
                progress_pct=82,
                event_type="model_testing_completed",
            )
            _emit_stage_marker(
                step="backtest",
                message="Decision stage completed",
                progress_pct=85,
                event_type="decision_stage_completed",
            )
            _emit_stage_marker(
                step="backtest",
                message="Backtest completed",
                progress_pct=88,
                event_type="backtest_completed",
            )
        else:
            _emit_stage_marker(
                step="dataset",
                message="Preparing backtest dataset",
                progress_pct=32,
                event_type="backtest_dataset_preparing",
            )
            summary["failed_stage"] = "trainpipeline_backtest"
            backtest_dataset = await _ensure_dataset(
                logger=logger,
                dataset_root=dataset_root,
                symbol=symbol,
                timeframe=timeframe,
                start_date=backtest_start_date,
                end_date=backtest_end_date,
                required_filename=f"features_{timeframe}.parquet",
                feature_context=feature_context,
                artifact_dir=backtest_dataset_artifact_dir,
            )
            summary["dataset"]["backtest"] = {
                "source": backtest_dataset["source"],
                **dict(backtest_dataset["dataset"]),
            }
            if backtest_dataset["trainpipeline_result"] is not None:
                summary["trainpipeline"]["backtest"] = backtest_dataset["trainpipeline_result"]
            _emit_stage_marker(
                step="dataset",
                message="Backtest dataset is ready",
                progress_pct=38,
                event_type="backtest_dataset_ready",
            )
            _emit_stage_marker(
                step="dataset",
                message="Dataset stage completed",
                progress_pct=40,
                event_type="dataset_stage_completed",
            )

            decision_cfg = dict(config.get("decision") or {})
            paper_cfg = dict(config.get("paperbroker") or {})
            paper_cfg["artifact_root"] = str(paperbroker_artifact_root)
            if isinstance(summary.get("config"), dict):
                summary["config"].setdefault("paperbroker", {})
                if isinstance(summary["config"]["paperbroker"], dict):
                    summary["config"]["paperbroker"]["artifact_root"] = str(paperbroker_artifact_root)
            paper_setup = _build_paperbroker_setup(
                symbol=symbol,
                timeframe=timeframe,
                backtest_start_dt=backtest_start_dt,
                backtest_end_dt=backtest_end_dt,
                paper_cfg=paper_cfg,
            )
            paper_runner = PaperBrokerRunner()
            paper_setup_result = await paper_runner.configure(paper_setup)
            summary["paperbroker"] = {
                "setup": paper_setup_result,
                "stats": None,
            }

            backtest_features_path = str(backtest_dataset["dataset"].get("features_dataset_path") or "").strip()
            if not backtest_features_path:
                backtest_features_path = str(backtest_dataset["dataset"].get("dataset_path") or "").strip()
            if not backtest_features_path:
                raise RuntimeError("Backtest features dataset path not found")

            _emit_stage_marker(
                step="backtest",
                message="Generating strategy signals",
                progress_pct=74,
                event_type="strategy_signals_generating",
            )
            _emit_stage_marker(
                step="backtest",
                message="Backtest is running",
                progress_pct=78,
                event_type="backtest_running",
            )
            summary["failed_stage"] = "rule_strategy_pipeline"

            async def _emit_rule_decision(payload: Dict[str, Any]):
                await paper_runner.process_decision_payload(
                    dict(payload),
                    source_topic="decisions.replay",
                )

            strategy_runner = RuleStrategyRunner()
            try:
                strategy_result = await strategy_runner.run(
                    {
                        "strategy_payload": strategy_payload,
                        "required_features": list(strategy_required_features or []),
                        "feature_columns": list(feature_columns),
                        "features_parquet_path": backtest_features_path,
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "start_date": backtest_start_date,
                        "end_date": backtest_end_date,
                        "holding_bars": 3,
                        "decision": dict(decision_cfg),
                        "on_signal": _emit_rule_decision,
                    },
                    logger=logger,
                )
            finally:
                await paper_runner.finalize()

            paper_stats = paper_runner.get_stats()
            summary["modelinference"] = {
                "mode": "rule_based_replay",
                "model_id": None,
                "processed_count": int(strategy_result.get("processed_count", 0) or 0),
                "predicted_count": int(strategy_result.get("published_count", 0) or 0),
                "emitted_count": int(strategy_result.get("published_count", 0) or 0),
                "dropped_count": int(strategy_result.get("dropped_count", 0) or 0),
                "missing_feature_event_count": 0,
            }
            summary["decision"] = {
                "setup": {
                    "mode": "rule_based",
                    "strategy_name": strategy_name,
                    "strategy_direction": strategy_direction,
                },
                "stats": dict(strategy_result),
            }
            if summary.get("paperbroker") is None:
                summary["paperbroker"] = {}
            summary["paperbroker"]["stats"] = dict(paper_stats)
            _emit_stage_marker(
                step="backtest",
                message="Strategy stage completed",
                progress_pct=85,
                event_type="strategy_stage_completed",
            )
            _emit_stage_marker(
                step="backtest",
                message="Backtest completed",
                progress_pct=88,
                event_type="backtest_completed",
            )

        _validate_parquet_security(summary)
        summary["failed_stage"] = None
        summary["status"] = "completed"
    except Exception as exc:
        summary["status"] = "failed"
        if summary.get("failed_stage") is None:
            summary["failed_stage"] = "runtime"
        summary["error"] = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
        }
        raise
    finally:
        run_finished = _utc_now()
        summary["finished_utc"] = run_finished.strftime("%Y-%m-%dT%H:%M:%SZ")
        summary["duration_sec"] = float((run_finished - run_started).total_seconds())
        try:
            _write_v2_result_files(summary=summary, run_dir=run_dir)
        except Exception as finalize_exc:
            # If the run already failed, do not mask the original failure with finalize-time errors.
            if summary.get("status") == "failed":
                logger.exception("Writing the result file failed, keeping the original error: %s", finalize_exc)
                error_payload = summary.get("error") if isinstance(summary.get("error"), dict) else {}
                error_payload["finalize_error"] = str(finalize_exc)
                summary["error"] = error_payload
            else:
                raise

    return summary


def main():
    parser = argparse.ArgumentParser(description="ModelTrainer single-process runtime")
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default="INFO",
        help="Log level",
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="Print the active config without running and exit",
    )
    args = parser.parse_args()

    set_log_level(args.log_level)
    logger = get_logger(__name__)
    config = _load_job_config()

    if args.print_config:
        print(json.dumps(config, ensure_ascii=True, indent=2))
        return

    try:
        result = asyncio.run(run_once(config=config, logger=logger))
        logger.info(
            "Run completed - "
            f"run_id={result.get('run_id')}, status={result.get('status')}, "
            f"train_dataset_source={result.get('dataset', {}).get('training', {}).get('source')}, "
            f"backtest_dataset_source={result.get('dataset', {}).get('backtest', {}).get('source')}"
        )
    except Exception as exc:
        logger.error(f"Run failed: {exc}")
        logger.exception(exc)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
