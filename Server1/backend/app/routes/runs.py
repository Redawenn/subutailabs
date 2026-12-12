import asyncio
import csv
import io
import json
import math
import zipfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import asyncpg
import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse

from services.shared_contracts.feature_engine import (
    FEATURE_OP_CATALOG_VERSION,
    FEATURE_SCHEMA_VERSION,
    build_compiled_config_hash,
    collect_required_source_groups_from_compiled_cards,
    compress_compiled_run_config,
)
from services.shared_contracts.run_contracts import RunDispatchMessage, utc_now_iso

from ..database import get_db_pool
from ..dependencies import get_current_user, get_settings
from ..idempotency import (
    build_request_hash,
    check_or_begin_idempotent_request,
    finalize_idempotent_request,
    normalize_idempotency_key,
)
from ..models import (
    BasicRuleBasedRunCreateRequest,
    BasicRunCreateRequest,
    BasicRunOptionsResponse,
    CampaignTrialRowResponse,
    CampaignTrialsResponse,
    RunArtifactResponse,
    RunCompilePreviewRequest,
    RunCompilePreviewResponse,
    RunCreateRequest,
    RunCreateResponse,
    RunDetailResponse,
    RunTradeRowResponse,
    RunTradesListResponse,
    RunEstimateProfileRequest,
    RunEstimateProfileResponse,
    RunEventResponse,
    RunEventStreamSessionResponse,
    RunLaunchPreviewResponse,
    RunAnalyticsResponse,
    RunModelInsightsResponse,
    RunPriceSeriesResponse,
    RunPriceSeriesPointResponse,
    RunPriceSeriesTradeResponse,
    RunSummaryResponse,
    RuleBasedRunCreateRequest,
    SavedModelCreateRequest,
)
from ..repositories import (
    replace_run_trade_rows_from_df,
    run_artifact_row_to_response,
    run_event_row_to_response,
    run_row_to_summary,
)
from ..rate_limit import enforce_rate_limit
from ..services.entitlements import (
    EntitlementContext,
    capability_enabled,
    ensure_entity_create_allowed,
    ensure_artifact_export_allowed,
    ensure_dataset_window_limits,
    ensure_feature_plan_allowed,
    ensure_monthly_run_allowance,
    ensure_optimizer_request_allowed,
    ensure_parallel_run_capacity,
    ensure_saved_model_usable_for_run,
    ensure_shap_request_allowed,
    ensure_trades_csv_export_allowed,
    filter_artifact_keys_for_export_tier,
    get_required_limit_int,
    resolve_entitlement_context,
)
from ..services.usage_accounting import finalize_run_usage_from_terminal_event, reserve_usage
from ..security import issue_stream_token, verify_stream_token
from ..utils.date_utils import parse_ddmmyyyy_or_422, validate_non_overlapping_windows_or_422
from ..utils.basic_mode import (
    BASIC_ALLOWED_SYMBOLS,
    BASIC_DEFAULT_DATA_SOURCES,
    BASIC_DEFAULT_SOURCE_GROUPS,
    BASIC_MARKET_TYPE,
    BASIC_PROVIDER,
    build_basic_dataset_name,
    build_basic_feature_plan_ui_spec,
    build_basic_feature_set_name,
    build_basic_label_set_name,
    build_basic_label_spec,
    build_basic_model_name,
    build_basic_modeltrainer_preset,
    build_basic_options_payload,
    build_basic_rule_based_strategy_name,
    build_basic_rule_based_template,
    build_basic_rule_based_template_feature_plan_ui_spec,
)
from ..utils.feature_compile_utils import compile_feature_plan_or_422
from ..utils.json_utils import parse_json_dict_lenient, parse_json_dict_strict, parse_json_list_strict
from ..utils.label_compile_utils import compile_label_spec_or_422
from ..utils.run_access import ensure_run_exists_and_owned_or_404_403
from ..utils.strategy_compile_utils import compile_strategy_or_422
from .models_catalog import _normalize_model_payload


TERMINAL_STATES = {"completed", "failed", "canceled"}
STREAM_POLL_INTERVAL_SECONDS = 1.0
RUNTIME_SOURCE_GROUPS = {"aggtrade", "metrics", "markprice"}
PCT_TO_BPS = 100.0
ROUND_TRIP_MULTIPLIER = 2.0
# Number of daily bars (rows) per timeframe: 1440 minutes / timeframe minutes.
ROWS_PER_DAY_BY_TIMEFRAME = {"5m": 288, "15m": 96, "30m": 48, "1h": 24, "4h": 6}
ROWS_PER_5M_DAY = ROWS_PER_DAY_BY_TIMEFRAME["5m"]
CAMPAIGN_ARTIFACT_KEYS = {
    "optimizer_runs",
    "optimizer_best_models",
    "optimizer_summary",
    "optimizer_pareto",
}
CAMPAIGN_STATUS_FILTERS = {"all", "success", "failed"}
CAMPAIGN_GATE_FILTERS = {"all", "passed", "failed"}
CAMPAIGN_SORT_KEYS = {
    "run_index_desc",
    "run_index_asc",
    "rank_score_desc",
    "rank_score_asc",
    "mean_net_desc",
    "mean_net_asc",
    "trade_count_desc",
    "trade_count_asc",
}
CAMPAIGN_TRIAL_MODEL_FILES = {
    "oof_predictions": "oof_predictions.parquet",
    "train_report": "train_report.json",
    "shap_report": "shap_report.json",
    "shap_ret_oof": "shap_ret_oof.parquet",
    "shap_unc_oof": "shap_unc_oof.parquet",
}
TIMEFRAME_TO_MINUTES = {
    "5m": 5,
    "10m": 10,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])

RUN_CREATE_RATE_LIMIT_PER_MINUTE = 6
RUN_STREAM_SESSION_RATE_LIMIT_PER_MINUTE = 30
RUN_ARTIFACT_ACCESS_RATE_LIMIT_PER_MINUTE = 60
RUN_TRADES_EXPORT_RATE_LIMIT_PER_MINUTE = 30
RUN_IDEMPOTENCY_ENDPOINT_ADVANCED = "runs.create.advanced"
RUN_IDEMPOTENCY_ENDPOINT_RULE_BASED = "runs.create.rule_based"
RUN_IDEMPOTENCY_ENDPOINT_BASIC = "runs.create.basic"
RUN_IDEMPOTENCY_ENDPOINT_BASIC_RULE_BASED = "runs.create.basic_rule_based"


async def _enforce_user_rate_limit(
    request: Request,
    *,
    user_id: str,
    bucket: str,
    limit_per_minute: int,
) -> None:
    await enforce_rate_limit(
        request,
        bucket=bucket,
        actor=f"user:{str(user_id).strip()}",
        limit=int(limit_per_minute),
        window_seconds=60,
    )


def _replay_run_create_response_or_500(payload: Optional[Dict[str, Any]]) -> RunCreateResponse:
    try:
        return RunCreateResponse.model_validate(dict(payload or {}))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Idempotency replay payload is invalid",
        ) from exc


def _build_default_policy(feature_columns: List[str]) -> Dict[str, Any]:
    return {
        "modeltrainer": {
            "model_name": None,
            "primary_horizon_bars": None,
            "n_folds": None,
            "min_train_bars": None,
            "purge_bars": None,
            "embargo_bars": None,
            "unc_floor_bps": None,
            "optimizer_enabled": False,
            "optimizer_max_runs": None,
            "optimizer_seed": None,
            "shap_enabled": False,
            "feature_columns": list(feature_columns),
        },
        "decision": {
            "buffer_bps": None,
            "min_edge_score": None,
            "min_confidence": None,
            "unc_floor_bps": None,
            "fee_bps": None,
            "spread_bps": None,
            "slippage_bps": None,
        },
        "paperbroker": {
            "initial_balance": None,
            "equity_fraction": None,
            "leverage": None,
        },
    }


def _build_execution_policy_from_request(
    *,
    decision_payload: Dict[str, Any],
    paperbroker_payload: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    commission_bps = float(decision_payload["commission_pct"]) * PCT_TO_BPS * ROUND_TRIP_MULTIPLIER
    spread_bps = float(decision_payload["spread_pct"]) * PCT_TO_BPS * ROUND_TRIP_MULTIPLIER
    slippage_bps = float(decision_payload["slippage_pct"]) * PCT_TO_BPS * ROUND_TRIP_MULTIPLIER

    decision_policy = {
        "buffer_bps": float(decision_payload["min_expected_net_return_pct"]) * PCT_TO_BPS,
        "min_edge_score": float(decision_payload["min_signal_strength"]),
        "min_confidence": float(decision_payload.get("min_confidence", 0.5)),
        "unc_floor_bps": float(decision_payload["uncertainty_floor_pct"]) * PCT_TO_BPS,
        "fee_bps": float(commission_bps),
        "spread_bps": float(spread_bps),
        "slippage_bps": float(slippage_bps),
    }
    paperbroker_policy = {
        "initial_balance": float(paperbroker_payload["initial_balance"]),
        "equity_fraction": float(paperbroker_payload["equity_fraction"]),
        "leverage": float(paperbroker_payload["leverage"]),
    }
    return {
        "decision": decision_policy,
        "paperbroker": paperbroker_policy,
    }


def _resolve_optimizer_policy(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = dict(payload or {})
    enabled = bool(raw.get("enabled", False))
    if not enabled:
        return {
            "optimizer_enabled": False,
            "optimizer_max_runs": None,
            "optimizer_seed": None,
        }

    max_runs = raw.get("max_runs")
    if max_runs is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="optimizer.max_runs is required (enabled=true)",
        )
    try:
        max_runs_value = int(max_runs)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="optimizer.max_runs must be an integer",
        ) from exc
    if max_runs_value < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="optimizer.max_runs must be at least 1",
        )

    seed_raw = raw.get("seed")
    if seed_raw is None:
        seed_value = 42
    else:
        try:
            seed_value = int(seed_raw)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="optimizer.seed must be an integer",
            ) from exc

    return {
        "optimizer_enabled": True,
        "optimizer_max_runs": int(max_runs_value),
        "optimizer_seed": int(seed_value),
    }


def _resolve_shap_policy(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = dict(payload or {})
    return {
        "shap_enabled": bool(raw.get("enabled", False)),
    }


def _resolve_effective_shap_enabled(*, requested_shap_enabled: bool, optimizer_enabled: bool) -> bool:
    if optimizer_enabled:
        return False
    return bool(requested_shap_enabled)


def _resolve_runtime_source_groups(raw: Any, *, field_name: str) -> List[str]:
    groups = []
    seen = set()
    for item in parse_json_list_strict(raw, field_name=field_name, subject_label=""):
        group = str(item or "").strip().lower()
        if not group:
            continue
        if group not in RUNTIME_SOURCE_GROUPS:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Unsupported runtime source group: {group}",
            )
        if group in seen:
            continue
        seen.add(group)
        groups.append(group)
    return groups


def _build_modeltrainer_policy(
    *,
    base_policy: Dict[str, Any],
    modeltrainer_override: Dict[str, Any],
    feature_columns: List[str],
) -> Dict[str, Any]:
    resolved = dict(base_policy)
    for key, value in dict(modeltrainer_override or {}).items():
        if key in {"feature_columns", "shap_enabled"}:
            continue
        if value is None:
            continue
        resolved[str(key)] = value
    resolved["feature_columns"] = list(feature_columns)
    return resolved


def _resolve_run_name(*, payload_name: Optional[str], dataset_name: str, symbol: str) -> str:
    raw = str(payload_name or "").strip()
    if raw:
        return raw
    stamp = utc_now_iso().replace("-", "").replace(":", "").replace("T", "-").replace("Z", "")
    return f"{dataset_name} [{symbol}] {stamp}"


def _timeframe_minutes_or_422(timeframe: str) -> int:
    normalized = str(timeframe or "").strip().lower()
    minutes = TIMEFRAME_TO_MINUTES.get(normalized)
    if minutes is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported timeframe: {timeframe}",
        )
    return int(minutes)


def _resolve_label_horizon_bars_or_422(*, horizon_bars_5m: int, dataset_timeframe: str) -> int:
    base_minutes = 5
    dataset_minutes = _timeframe_minutes_or_422(dataset_timeframe)
    horizon_minutes = int(horizon_bars_5m) * base_minutes
    if horizon_minutes <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid label horizon",
        )
    if horizon_minutes % dataset_minutes != 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Label horizon is not compatible with the selected dataset timeframe: "
                f"{horizon_minutes}m horizon, {dataset_timeframe} timeframe"
            ),
        )
    resolved = horizon_minutes // dataset_minutes
    if resolved <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Label horizon is invalid for the dataset timeframe",
        )
    return int(resolved)


def _assert_feature_dataset_compatibility(*, dataset_groups: List[str], feature_groups: List[str]):
    missing = sorted(set(feature_groups) - set(dataset_groups))
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Feature set is not compatible with the selected dataset",
                "required_source_groups": sorted(set(feature_groups)),
                "dataset_source_groups": sorted(set(dataset_groups)),
                "missing_groups": missing,
            },
        )


def _assert_label_dataset_compatibility(*, dataset_groups: List[str], label_groups: List[str]):
    missing = sorted(set(label_groups) - set(dataset_groups))
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Label set is not compatible with the selected dataset",
                "required_source_groups": sorted(set(label_groups)),
                "dataset_source_groups": sorted(set(dataset_groups)),
                "missing_groups": missing,
            },
        )


def _expected_model_objective_for_label(output_format: str) -> str:
    normalized = str(output_format or "").strip().lower()
    if normalized == "regression":
        return "regression"
    if normalized == "binary_classification":
        return "binary_classification"
    if normalized in {"three_class_classification", "multi_class_classification"}:
        return "multiclass_classification"
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Unsupported label output_format: {output_format}",
    )


def _assert_model_label_compatibility(*, model_objective: str, label_output_format: str):
    expected = _expected_model_objective_for_label(label_output_format)
    actual = str(model_objective or "").strip().lower()
    if actual != expected:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Model is not compatible with the selected label output format",
                "label_output_format": str(label_output_format),
                "model_objective": actual,
                "expected_model_objective": expected,
            },
        )


def _build_compiled_run_config(
    *,
    dataset_row: asyncpg.Record,
    feature_set_row: asyncpg.Record,
    label_set_row: asyncpg.Record,
    resolved_label_horizon_bars: int,
    policy: Dict[str, Any],
) -> Dict[str, Any]:
    feature_plan = parse_json_dict_strict(
        feature_set_row["canonical_plan_payload_json"],
        field_name="saved_feature_sets.canonical_plan_payload_json",
        subject_label="",
    )
    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="",
    )
    label_spec = parse_json_dict_strict(
        label_set_row["canonical_label_spec_json"],
        field_name="saved_label_sets.canonical_label_spec_json",
        subject_label="",
    )
    label_class_mapping = parse_json_dict_strict(
        label_set_row["class_mapping_json"],
        field_name="saved_label_sets.class_mapping_json",
        subject_label="",
    )
    return {
        "run_type": "model",
        "schema_version": int(feature_set_row["schema_version"]),
        "op_catalog_version": int(feature_set_row["op_catalog_version"]),
        "symbol": str(dataset_row["symbol"]).upper().strip(),
        "timeframe": str(dataset_row["timeframe"]).strip(),
        "start_date": str(dataset_row["train_start_date"]).strip(),
        "end_date": str(dataset_row["train_end_date"]).strip(),
        "backtest_start_date": str(dataset_row["backtest_start_date"]).strip(),
        "backtest_end_date": str(dataset_row["backtest_end_date"]).strip(),
        "feature_mode": str(feature_set_row["feature_mode"]).strip().lower(),
        "feature_plan": feature_plan,
        "feature_columns": list(feature_columns),
        "canonical_plan_hash": str(feature_set_row["canonical_plan_hash"]),
        "max_lookback_bars": int(feature_set_row["max_lookback_bars"]),
        "label_schema_version": int(label_set_row["schema_version"]),
        "label_engine_version": str(label_set_row["label_engine_version"]),
        "label_name": str(label_set_row["name"]),
        "label_spec": label_spec,
        "label_spec_hash": str(label_set_row["label_spec_hash"]),
        "label_objective": str(label_set_row["objective"]),
        "label_output_format": str(label_set_row["output_format"]),
        "label_target_column": str(label_set_row["target_column"]),
        "resolved_horizon_bars": int(resolved_label_horizon_bars),
        "label_class_mapping": label_class_mapping,
        "modeltrainer": dict(policy["modeltrainer"]),
        "decision": dict(policy["decision"]),
        "paperbroker": dict(policy["paperbroker"]),
    }


def _build_rule_based_compiled_run_config(
    *,
    dataset_row: asyncpg.Record,
    feature_set_row: asyncpg.Record,
    strategy_row: asyncpg.Record,
    policy: Dict[str, Any],
) -> Dict[str, Any]:
    feature_plan = parse_json_dict_strict(
        feature_set_row["canonical_plan_payload_json"],
        field_name="saved_feature_sets.canonical_plan_payload_json",
        subject_label="",
    )
    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="",
    )
    strategy_payload = parse_json_dict_strict(
        strategy_row["canonical_strategy_payload_json"],
        field_name="saved_strategies.canonical_strategy_payload_json",
        subject_label="",
    )
    strategy_required_features = parse_json_list_strict(
        strategy_row["required_features_json"],
        field_name="saved_strategies.required_features_json",
        subject_label="",
    )
    return {
        "run_type": "rule_based",
        "schema_version": int(feature_set_row["schema_version"]),
        "op_catalog_version": int(feature_set_row["op_catalog_version"]),
        "strategy_schema_version": int(strategy_row["schema_version"]),
        "strategy_op_catalog_version": int(strategy_row["op_catalog_version"]),
        "symbol": str(dataset_row["symbol"]).upper().strip(),
        "timeframe": str(dataset_row["timeframe"]).strip(),
        "start_date": str(dataset_row["train_start_date"]).strip(),
        "end_date": str(dataset_row["train_end_date"]).strip(),
        "backtest_start_date": str(dataset_row["backtest_start_date"]).strip(),
        "backtest_end_date": str(dataset_row["backtest_end_date"]).strip(),
        "feature_mode": str(feature_set_row["feature_mode"]).strip().lower(),
        "feature_plan": feature_plan,
        "feature_columns": list(feature_columns),
        "canonical_plan_hash": str(feature_set_row["canonical_plan_hash"]),
        "max_lookback_bars": int(feature_set_row["max_lookback_bars"]),
        "strategy_name": str(strategy_row["name"]),
        "strategy_direction": str(strategy_row["direction"]),
        "strategy_required_features": list(strategy_required_features),
        "strategy_canonical_hash": str(strategy_row["canonical_strategy_hash"]),
        "strategy_payload": strategy_payload,
        "modeltrainer": {},
        "decision": dict(policy["decision"]),
        "paperbroker": dict(policy["paperbroker"]),
    }


def _build_snapshot_config(
    *,
    dataset_row: asyncpg.Record,
    feature_set_row: asyncpg.Record,
    label_set_row: asyncpg.Record,
    resolved_label_horizon_bars: int,
    model_row: asyncpg.Record,
    config_hash: str,
    policy: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "run_type": "model",
        "dataset": {
            "id": str(dataset_row["id"]),
            "name": str(dataset_row["name"]),
            "provider": str(dataset_row["provider"]),
            "market_type": str(dataset_row["market_type"]),
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
            "train_start_date": str(dataset_row["train_start_date"]),
            "train_end_date": str(dataset_row["train_end_date"]),
            "backtest_start_date": str(dataset_row["backtest_start_date"]),
            "backtest_end_date": str(dataset_row["backtest_end_date"]),
            "source_groups": _resolve_runtime_source_groups(
                dataset_row["source_groups_json"],
                field_name="saved_datasets.source_groups_json",
            ),
        },
        "feature_set": {
            "id": str(feature_set_row["id"]),
            "name": str(feature_set_row["name"]),
            "feature_mode": str(feature_set_row["feature_mode"]),
            "feature_plan_ui_spec": parse_json_dict_strict(
                feature_set_row["feature_plan_ui_spec"],
                field_name="saved_feature_sets.feature_plan_ui_spec",
                subject_label="",
            ),
            "feature_columns": parse_json_list_strict(
                feature_set_row["feature_columns_json"],
                field_name="saved_feature_sets.feature_columns_json",
                subject_label="",
            ),
            "required_source_groups": _resolve_runtime_source_groups(
                feature_set_row["required_source_groups_json"],
                field_name="saved_feature_sets.required_source_groups_json",
            ),
            "canonical_plan_hash": str(feature_set_row["canonical_plan_hash"]),
            "max_lookback_bars": int(feature_set_row["max_lookback_bars"]),
            "schema_version": int(feature_set_row["schema_version"]),
            "op_catalog_version": int(feature_set_row["op_catalog_version"]),
        },
        "label_set": {
            "id": str(label_set_row["id"]),
            "name": str(label_set_row["name"]),
            "objective": str(label_set_row["objective"]),
            "output_format": str(label_set_row["output_format"]),
            "target_column": str(label_set_row["target_column"]),
            "label_spec_hash": str(label_set_row["label_spec_hash"]),
            "resolved_horizon_bars": int(resolved_label_horizon_bars),
            "label_spec": parse_json_dict_strict(
                label_set_row["canonical_label_spec_json"],
                field_name="saved_label_sets.canonical_label_spec_json",
                subject_label="",
            ),
            "class_mapping": parse_json_dict_strict(
                label_set_row["class_mapping_json"],
                field_name="saved_label_sets.class_mapping_json",
                subject_label="",
            ),
            "required_source_groups": _resolve_runtime_source_groups(
                label_set_row["required_source_groups_json"],
                field_name="saved_label_sets.required_source_groups_json",
            ),
            "schema_version": int(label_set_row["schema_version"]),
            "label_engine_version": str(label_set_row["label_engine_version"]),
        },
        "model": {
            "id": str(model_row["id"]),
            "name": str(model_row["name"]),
            "model_type": str(model_row["model_type"]),
            "objective": str(model_row["objective"]),
            "validation_strategy": str(model_row["validation_strategy"]),
        },
        "notify_on_completion": False,
        "config_hash": str(config_hash),
        "modeltrainer": dict(policy["modeltrainer"]),
        "decision": dict(policy["decision"]),
        "paperbroker": dict(policy["paperbroker"]),
    }


def _build_rule_based_snapshot_config(
    *,
    dataset_row: asyncpg.Record,
    feature_set_row: asyncpg.Record,
    strategy_row: asyncpg.Record,
    config_hash: str,
    policy: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "run_type": "rule_based",
        "dataset": {
            "id": str(dataset_row["id"]),
            "name": str(dataset_row["name"]),
            "provider": str(dataset_row["provider"]),
            "market_type": str(dataset_row["market_type"]),
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
            "train_start_date": str(dataset_row["train_start_date"]),
            "train_end_date": str(dataset_row["train_end_date"]),
            "backtest_start_date": str(dataset_row["backtest_start_date"]),
            "backtest_end_date": str(dataset_row["backtest_end_date"]),
            "source_groups": _resolve_runtime_source_groups(
                dataset_row["source_groups_json"],
                field_name="saved_datasets.source_groups_json",
            ),
        },
        "feature_set": {
            "id": str(feature_set_row["id"]),
            "name": str(feature_set_row["name"]),
            "feature_mode": str(feature_set_row["feature_mode"]),
            "feature_plan_ui_spec": parse_json_dict_strict(
                feature_set_row["feature_plan_ui_spec"],
                field_name="saved_feature_sets.feature_plan_ui_spec",
                subject_label="",
            ),
            "feature_columns": parse_json_list_strict(
                feature_set_row["feature_columns_json"],
                field_name="saved_feature_sets.feature_columns_json",
                subject_label="",
            ),
            "required_source_groups": _resolve_runtime_source_groups(
                feature_set_row["required_source_groups_json"],
                field_name="saved_feature_sets.required_source_groups_json",
            ),
            "canonical_plan_hash": str(feature_set_row["canonical_plan_hash"]),
            "max_lookback_bars": int(feature_set_row["max_lookback_bars"]),
            "schema_version": int(feature_set_row["schema_version"]),
            "op_catalog_version": int(feature_set_row["op_catalog_version"]),
        },
        "strategy": {
            "id": str(strategy_row["id"]),
            "name": str(strategy_row["name"]),
            "direction": str(strategy_row["direction"]),
            "canonical_strategy_payload": parse_json_dict_strict(
                strategy_row["canonical_strategy_payload_json"],
                field_name="saved_strategies.canonical_strategy_payload_json",
                subject_label="",
            ),
            "required_features": parse_json_list_strict(
                strategy_row["required_features_json"],
                field_name="saved_strategies.required_features_json",
                subject_label="",
            ),
            "canonical_strategy_hash": str(strategy_row["canonical_strategy_hash"]),
            "schema_version": int(strategy_row["schema_version"]),
            "op_catalog_version": int(strategy_row["op_catalog_version"]),
        },
        "notify_on_completion": False,
        "config_hash": str(config_hash),
        "decision": dict(policy["decision"]),
        "paperbroker": dict(policy["paperbroker"]),
    }


def _normalize_json_value(value: Any):
    if value is None:
        return None
    if isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if value != value:
            return None
        if value == float("inf") or value == float("-inf"):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): _normalize_json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_json_value(v) for v in value]
    return str(value)


def _json_payload_to_rows(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        rows: List[Dict[str, Any]] = []
        for item in payload:
            if isinstance(item, dict):
                rows.append({str(k): _normalize_json_value(v) for k, v in item.items()})
            else:
                rows.append({"value": _normalize_json_value(item)})
        return rows

    if isinstance(payload, dict):
        models = payload.get("models")
        if isinstance(models, list):
            rows = []
            for item in models:
                if isinstance(item, dict):
                    rows.append({str(k): _normalize_json_value(v) for k, v in item.items()})
                else:
                    rows.append({"value": _normalize_json_value(item)})
            if rows:
                return rows
        return [{str(k): _normalize_json_value(v) for k, v in payload.items()}]

    return [{"value": _normalize_json_value(payload)}]


def _load_preview_df(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return pd.read_parquet(path)
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix == ".json":
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        return pd.DataFrame(_json_payload_to_rows(payload))
    if suffix in {".jsonl", ".ndjson"}:
        rows: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except Exception:
                    rows.append({"line": line})
                    continue
                row_list = _json_payload_to_rows(payload)
                if row_list:
                    rows.append(row_list[0])
        return pd.DataFrame(rows)
    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail=f"Preview does not support this file type: {suffix}",
    )


def _read_stream_claims_from_cookie(*, request: Request, settings) -> Dict[str, str]:
    token = str(request.cookies.get(settings.stream_cookie_name) or "").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Event stream cookie not found",
        )
    try:
        return verify_stream_token(token=token, secret=settings.stream_token_secret)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid event stream cookie: {exc}",
        ) from exc


def _estimate_rows(*, timeframe: str, start_date: str, end_date: str) -> int:
    rows_per_day = ROWS_PER_DAY_BY_TIMEFRAME.get(str(timeframe).strip().lower(), ROWS_PER_5M_DAY)
    start_dt = parse_ddmmyyyy_or_422(start_date, "start_date")
    end_dt = parse_ddmmyyyy_or_422(end_date, "end_date")
    if end_dt < start_dt:
        return 0
    return int((end_dt - start_dt).days + 1) * rows_per_day


def _normalize_basic_symbol_or_422(raw_symbol: str) -> str:
    symbol = str(raw_symbol or "").strip().upper()
    if symbol not in set(BASIC_ALLOWED_SYMBOLS):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported symbol: {symbol}",
        )
    return symbol


def _humanize_key(key: str) -> str:
    return str(key or "").strip().replace("_", " ").title()


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _complexity_tier_from_score(score: int) -> str:
    if int(score) <= 34:
        return "low"
    if int(score) <= 69:
        return "medium"
    return "high"


def _compute_estimated_run_profile(
    *,
    rows_total: int,
    feature_count: int,
    max_lookback_bars: int,
    validation_strategy: str,
    objective: str,
    optimizer_enabled: bool,
    optimizer_max_runs: Optional[int],
    shap_enabled: bool,
) -> Dict[str, Any]:
    rows_norm = _clamp(math.log10(max(int(rows_total or 0), 1)) / 7.0, 0.0, 1.0)
    features_norm = _clamp(float(max(int(feature_count or 0), 0)) / 300.0, 0.0, 1.0)
    lookback_norm = _clamp(math.log2(max(int(max_lookback_bars or 0), 0) + 1) / 10.0, 0.0, 1.0)

    validation_key = str(validation_strategy or "").strip().lower()
    if validation_key == "walk_forward":
        validation_factor = 1.25
    elif validation_key == "holdout":
        validation_factor = 1.00
    else:
        validation_factor = 1.10

    objective_key = str(objective or "").strip().lower()
    if objective_key == "multiclass_classification":
        objective_factor = 1.15
    elif objective_key == "binary_classification":
        objective_factor = 1.00
    elif objective_key == "regression":
        objective_factor = 0.95
    else:
        objective_factor = 1.00

    if not optimizer_enabled:
        optimizer_factor = 1.00
    else:
        max_runs = max(1, int(optimizer_max_runs or 1))
        optimizer_factor = max(1.6, min(max_runs, 30) * 0.55)

    shap_factor = 1.20 if shap_enabled and not optimizer_enabled else 1.00

    base = (0.45 * rows_norm) + (0.35 * features_norm) + (0.20 * lookback_norm)
    complexity_raw = base * validation_factor * objective_factor * optimizer_factor * shap_factor
    complexity_score = int(round(_clamp(complexity_raw * 100.0, 0.0, 100.0)))

    complexity_tier = _complexity_tier_from_score(complexity_score)

    center_minutes = 4.0 + (complexity_score * 0.6)
    min_minutes = max(2, int(math.floor(center_minutes * 0.75)))
    max_minutes = int(math.ceil(center_minutes * 1.25))
    if max_minutes < min_minutes:
        max_minutes = min_minutes

    return {
        "complexity_tier": complexity_tier,
        "complexity_score": complexity_score,
        "estimated_runtime_min_minutes": int(min_minutes),
        "estimated_runtime_max_minutes": int(max_minutes),
        "inputs_snapshot": {
            "rows_total": int(max(int(rows_total or 0), 0)),
            "feature_count": int(max(int(feature_count or 0), 0)),
            "max_lookback_bars": int(max(int(max_lookback_bars or 0), 0)),
            "validation_strategy": validation_key,
            "objective": objective_key,
            "optimizer_enabled": bool(optimizer_enabled),
            "optimizer_max_runs": int(optimizer_max_runs) if optimizer_max_runs is not None else None,
            "shap_enabled": bool(shap_enabled),
        },
    }


def _preview_validation() -> Dict[str, Any]:
    return {
        "valid": True,
        "checks": [
            {
                "key": "launch_preview",
                "label": "Launch preview validation",
                "status": "passed",
                "message": "Request is valid for launch at preview time.",
            }
        ],
    }


def _parse_json_list_value(raw: Any, *, field_name: str) -> List[Any]:
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"{field_name} must be a list",
            ) from exc
    if isinstance(value, list):
        return list(value)
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{field_name} must be a list",
    )


def _preview_execution_from_payload(
    *,
    decision_payload: Dict[str, Any],
    paperbroker_payload: Dict[str, Any],
    policy: Dict[str, Any],
    notify_on_completion: bool,
    optimizer_policy: Optional[Dict[str, Any]] = None,
    shap_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    resolved_optimizer = dict(optimizer_policy or {
        "optimizer_enabled": False,
        "optimizer_max_runs": None,
        "optimizer_seed": None,
    })
    resolved_shap = dict(shap_policy or {"shap_enabled": False})
    return {
        "decision_request": dict(decision_payload),
        "paperbroker_request": dict(paperbroker_payload),
        "policy": dict(policy),
        "optimizer": resolved_optimizer,
        "shap": resolved_shap,
        "notify_on_completion": bool(notify_on_completion),
    }


def _estimated_profile_response(
    *,
    rows_total: int,
    feature_count: int,
    max_lookback_bars: int,
    validation_strategy: str,
    objective: str,
    optimizer_enabled: bool = False,
    optimizer_max_runs: Optional[int] = None,
    shap_enabled: bool = False,
) -> RunEstimateProfileResponse:
    return RunEstimateProfileResponse(**_compute_estimated_run_profile(
        rows_total=rows_total,
        feature_count=feature_count,
        max_lookback_bars=max_lookback_bars,
        validation_strategy=validation_strategy,
        objective=objective,
        optimizer_enabled=optimizer_enabled,
        optimizer_max_runs=optimizer_max_runs,
        shap_enabled=shap_enabled,
    ))


async def _build_advanced_run_launch_preview(
    *,
    conn: asyncpg.Connection,
    payload: RunCreateRequest,
    user_id: str,
    entitlement_ctx: EntitlementContext,
) -> RunLaunchPreviewResponse:
    dataset_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, provider, market_type, symbol, timeframe,
            train_start_date, train_end_date, backtest_start_date, backtest_end_date,
            source_groups_json, estimated_train_rows, estimated_backtest_rows, status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.dataset_id,
        user_id,
    )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if str(dataset_row["status"]) != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The selected dataset is not ready")

    feature_set_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, feature_mode, feature_plan_ui_spec,
            canonical_plan_payload_json, canonical_plan_hash, max_lookback_bars,
            schema_version, op_catalog_version, feature_columns_json,
            required_source_groups_json, status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.feature_set_id,
        user_id,
    )
    if feature_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")
    if str(feature_set_row["status"]) != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The selected feature set is not ready")

    label_set_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, label_spec_json, canonical_label_spec_json,
            label_spec_hash, objective, output_format, target_column, class_mapping_json,
            required_source_fields_json, required_source_groups_json, horizon_bars,
            schema_version, label_engine_version, status
        FROM saved_label_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.label_set_id,
        user_id,
    )
    if label_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")
    if str(label_set_row["status"]) != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The selected label set is not ready")

    model_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, model_type, objective, validation_strategy,
            model_preset_key, modeltrainer_json, status
        FROM saved_models
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.model_id,
        user_id,
    )
    if model_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
    if str(model_row["status"]) != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The selected model is not ready")

    resolved_label_horizon_bars = _resolve_label_horizon_bars_or_422(
        horizon_bars_5m=int(label_set_row["horizon_bars"]),
        dataset_timeframe=str(dataset_row["timeframe"]).strip(),
    )
    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(str(dataset_row["train_start_date"]), "saved_dataset.train_start_date"),
        train_end=parse_ddmmyyyy_or_422(str(dataset_row["train_end_date"]), "saved_dataset.train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(str(dataset_row["backtest_start_date"]), "saved_dataset.backtest_start_date"),
        backtest_end=parse_ddmmyyyy_or_422(str(dataset_row["backtest_end_date"]), "saved_dataset.backtest_end_date"),
    )
    validate_non_overlapping_windows_or_422(
        str(dataset_row["train_start_date"]),
        str(dataset_row["train_end_date"]),
        str(dataset_row["backtest_start_date"]),
        str(dataset_row["backtest_end_date"]),
    )
    dataset_groups = _resolve_runtime_source_groups(dataset_row["source_groups_json"], field_name="saved_datasets.source_groups_json")
    feature_groups = _resolve_runtime_source_groups(feature_set_row["required_source_groups_json"], field_name="saved_feature_sets.required_source_groups_json")
    label_groups = _resolve_runtime_source_groups(label_set_row["required_source_groups_json"], field_name="saved_label_sets.required_source_groups_json")
    _assert_feature_dataset_compatibility(dataset_groups=dataset_groups, feature_groups=feature_groups)
    _assert_label_dataset_compatibility(dataset_groups=dataset_groups, label_groups=label_groups)
    _assert_model_label_compatibility(model_objective=str(model_row["objective"]), label_output_format=str(label_set_row["output_format"]))
    ensure_saved_model_usable_for_run(
        entitlement_ctx,
        model_type=str(model_row["model_type"]),
        model_preset_key=str(model_row["model_preset_key"]) if model_row["model_preset_key"] is not None else None,
    )

    compiled_feature_for_entitlement = compile_feature_plan_or_422(
        str(feature_set_row["feature_mode"]),
        parse_json_dict_strict(feature_set_row["feature_plan_ui_spec"], field_name="saved_feature_sets.feature_plan_ui_spec", subject_label=""),
    )
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature_for_entitlement["cards"]))
    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

    feature_columns = parse_json_list_strict(feature_set_row["feature_columns_json"], field_name="saved_feature_sets.feature_columns_json", subject_label="")
    modeltrainer_override = parse_json_dict_strict(model_row["modeltrainer_json"], field_name="saved_models.modeltrainer_json", subject_label="")
    policy = _build_default_policy(feature_columns)
    policy["modeltrainer"] = _build_modeltrainer_policy(
        base_policy=policy["modeltrainer"],
        modeltrainer_override=modeltrainer_override,
        feature_columns=feature_columns,
    )
    policy["modeltrainer"]["primary_horizon_bars"] = int(resolved_label_horizon_bars)
    policy["modeltrainer"]["label_objective"] = str(label_set_row["objective"])
    policy["modeltrainer"]["label_output_format"] = str(label_set_row["output_format"])
    policy["modeltrainer"]["label_spec_hash"] = str(label_set_row["label_spec_hash"])

    optimizer_policy = _resolve_optimizer_policy(payload.optimizer.model_dump(mode="python") if payload.optimizer is not None else None)
    ensure_optimizer_request_allowed(
        entitlement_ctx,
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
        requested_max_runs=optimizer_policy["optimizer_max_runs"],
    )
    shap_policy = _resolve_shap_policy(payload.shap.model_dump(mode="python") if payload.shap is not None else None)
    ensure_shap_request_allowed(entitlement_ctx, shap_enabled=bool(shap_policy["shap_enabled"]))
    policy["modeltrainer"]["optimizer_enabled"] = bool(optimizer_policy["optimizer_enabled"])
    policy["modeltrainer"]["optimizer_max_runs"] = optimizer_policy["optimizer_max_runs"]
    policy["modeltrainer"]["optimizer_seed"] = optimizer_policy["optimizer_seed"]
    policy["modeltrainer"]["shap_enabled"] = _resolve_effective_shap_enabled(
        requested_shap_enabled=bool(shap_policy["shap_enabled"]),
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
    )
    execution_policy = _build_execution_policy_from_request(
        decision_payload=payload.decision.model_dump(mode="python"),
        paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
    )
    policy["decision"].update(dict(execution_policy["decision"]))
    policy["paperbroker"].update(dict(execution_policy["paperbroker"]))

    compiled_run_config = _build_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        policy=policy,
    )
    config_hash = build_compiled_config_hash(compiled_run_config)
    snapshot_config = _build_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        model_row=model_row,
        config_hash=config_hash,
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    estimate = _estimated_profile_response(
        rows_total=int(dataset_row["estimated_train_rows"] or 0) + int(dataset_row["estimated_backtest_rows"] or 0),
        feature_count=len(feature_columns),
        max_lookback_bars=int(feature_set_row["max_lookback_bars"] or 0),
        validation_strategy=str(model_row["validation_strategy"] or ""),
        objective=str(model_row["objective"] or ""),
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
        optimizer_max_runs=optimizer_policy["optimizer_max_runs"],
        shap_enabled=bool(policy["modeltrainer"]["shap_enabled"]),
    )
    return RunLaunchPreviewResponse(
        mode="advanced",
        run_type="model",
        summary={
            "run_name": payload.run_name or None,
            "run_name_generated_on_confirm": not bool(str(payload.run_name or "").strip()),
            "notes": payload.notes or None,
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
        },
        dataset={
            "id": str(dataset_row["id"]),
            "name": str(dataset_row["name"]),
            "provider": str(dataset_row["provider"]),
            "market_type": str(dataset_row["market_type"]),
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
            "train_start_date": str(dataset_row["train_start_date"]),
            "train_end_date": str(dataset_row["train_end_date"]),
            "backtest_start_date": str(dataset_row["backtest_start_date"]),
            "backtest_end_date": str(dataset_row["backtest_end_date"]),
            "source_groups": dataset_groups,
            "estimated_train_rows": int(dataset_row["estimated_train_rows"] or 0),
            "estimated_backtest_rows": int(dataset_row["estimated_backtest_rows"] or 0),
        },
        feature_set=snapshot_config["feature_set"],
        label_set=snapshot_config["label_set"],
        model={
            **snapshot_config["model"],
            "model_preset_key": str(model_row["model_preset_key"]) if model_row["model_preset_key"] is not None else None,
            "modeltrainer": modeltrainer_override,
        },
        strategy=None,
        execution=_preview_execution_from_payload(
            decision_payload=payload.decision.model_dump(mode="python"),
            paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
            policy=policy,
            notify_on_completion=bool(payload.notify_on_completion),
            optimizer_policy=optimizer_policy,
            shap_policy={"shap_enabled": bool(policy["modeltrainer"]["shap_enabled"])},
        ),
        config={"snapshot_config": snapshot_config, "compiled_config": compiled_run_config, "config_hash": config_hash},
        validation=_preview_validation(),
        estimate_profile=estimate,
    )


async def _build_rule_based_run_launch_preview(
    *,
    conn: asyncpg.Connection,
    payload: RuleBasedRunCreateRequest,
    user_id: str,
    entitlement_ctx: EntitlementContext,
) -> RunLaunchPreviewResponse:
    strategy_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, dataset_id, feature_set_id, timeframe, direction,
            entry_rules_json, exit_rules_json, required_features_json,
            canonical_strategy_payload_json, canonical_strategy_hash,
            schema_version, op_catalog_version, status
        FROM saved_strategies
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.strategy_id,
        user_id,
    )
    if strategy_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")
    if str(strategy_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The selected strategy is not ready")

    dataset_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, provider, market_type, symbol, timeframe,
            train_start_date, train_end_date, backtest_start_date, backtest_end_date,
            source_groups_json, estimated_train_rows, estimated_backtest_rows, status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        strategy_row["dataset_id"],
        user_id,
    )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy dataset not found")
    if str(dataset_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Strategy dataset is not ready")

    feature_set_row = await conn.fetchrow(
        """
        SELECT
            id, user_id, name, feature_mode, feature_plan_ui_spec,
            canonical_plan_payload_json, canonical_plan_hash, max_lookback_bars,
            schema_version, op_catalog_version, feature_columns_json,
            required_source_groups_json, status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        strategy_row["feature_set_id"],
        user_id,
    )
    if feature_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy feature set not found")
    if str(feature_set_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Strategy feature set is not ready")

    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(str(dataset_row["train_start_date"]), "saved_dataset.train_start_date"),
        train_end=parse_ddmmyyyy_or_422(str(dataset_row["train_end_date"]), "saved_dataset.train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(str(dataset_row["backtest_start_date"]), "saved_dataset.backtest_start_date"),
        backtest_end=parse_ddmmyyyy_or_422(str(dataset_row["backtest_end_date"]), "saved_dataset.backtest_end_date"),
    )
    validate_non_overlapping_windows_or_422(
        str(dataset_row["train_start_date"]),
        str(dataset_row["train_end_date"]),
        str(dataset_row["backtest_start_date"]),
        str(dataset_row["backtest_end_date"]),
    )
    dataset_groups = _resolve_runtime_source_groups(dataset_row["source_groups_json"], field_name="saved_datasets.source_groups_json")
    feature_groups = _resolve_runtime_source_groups(feature_set_row["required_source_groups_json"], field_name="saved_feature_sets.required_source_groups_json")
    _assert_feature_dataset_compatibility(dataset_groups=dataset_groups, feature_groups=feature_groups)

    compiled_feature_for_entitlement = compile_feature_plan_or_422(
        str(feature_set_row["feature_mode"]),
        parse_json_dict_strict(feature_set_row["feature_plan_ui_spec"], field_name="saved_feature_sets.feature_plan_ui_spec", subject_label=""),
    )
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature_for_entitlement["cards"]))

    feature_columns = parse_json_list_strict(feature_set_row["feature_columns_json"], field_name="saved_feature_sets.feature_columns_json", subject_label="")
    required_features = parse_json_list_strict(strategy_row["required_features_json"], field_name="saved_strategies.required_features_json", subject_label="")
    missing_features = [feature for feature in required_features if feature not in set(feature_columns)]
    if missing_features:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Strategy required_features are not compatible with the selected feature set", "missing_features": missing_features},
        )
    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

    execution_policy = _build_execution_policy_from_request(
        decision_payload=payload.decision.model_dump(mode="python"),
        paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
    )
    policy = {
        "modeltrainer": {},
        "decision": dict(execution_policy["decision"]),
        "paperbroker": dict(execution_policy["paperbroker"]),
    }
    compiled_run_config = _build_rule_based_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        policy=policy,
    )
    config_hash = build_compiled_config_hash(compiled_run_config)
    snapshot_config = _build_rule_based_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        config_hash=config_hash,
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    estimate = _estimated_profile_response(
        rows_total=int(dataset_row["estimated_train_rows"] or 0) + int(dataset_row["estimated_backtest_rows"] or 0),
        feature_count=len(feature_columns),
        max_lookback_bars=int(feature_set_row["max_lookback_bars"] or 0),
        validation_strategy="rule_based",
        objective="rule_based",
    )
    return RunLaunchPreviewResponse(
        mode="rule_based",
        run_type="rule_based",
        summary={
            "run_name": payload.run_name or None,
            "run_name_generated_on_confirm": not bool(str(payload.run_name or "").strip()),
            "notes": payload.notes or None,
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
        },
        dataset={
            "id": str(dataset_row["id"]),
            "name": str(dataset_row["name"]),
            "provider": str(dataset_row["provider"]),
            "market_type": str(dataset_row["market_type"]),
            "symbol": str(dataset_row["symbol"]),
            "timeframe": str(dataset_row["timeframe"]),
            "train_start_date": str(dataset_row["train_start_date"]),
            "train_end_date": str(dataset_row["train_end_date"]),
            "backtest_start_date": str(dataset_row["backtest_start_date"]),
            "backtest_end_date": str(dataset_row["backtest_end_date"]),
            "source_groups": dataset_groups,
            "estimated_train_rows": int(dataset_row["estimated_train_rows"] or 0),
            "estimated_backtest_rows": int(dataset_row["estimated_backtest_rows"] or 0),
        },
        feature_set=snapshot_config["feature_set"],
        label_set=None,
        model=None,
        strategy={
            **snapshot_config["strategy"],
            "entry_rules": _parse_json_list_value(strategy_row["entry_rules_json"], field_name="saved_strategies.entry_rules_json"),
            "exit_rules": _parse_json_list_value(strategy_row["exit_rules_json"], field_name="saved_strategies.exit_rules_json"),
        },
        execution=_preview_execution_from_payload(
            decision_payload=payload.decision.model_dump(mode="python"),
            paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
            policy=policy,
            notify_on_completion=bool(payload.notify_on_completion),
        ),
        config={"snapshot_config": snapshot_config, "compiled_config": compiled_run_config, "config_hash": config_hash},
        validation=_preview_validation(),
        estimate_profile=estimate,
    )


async def _build_basic_model_run_launch_preview(
    *,
    conn: asyncpg.Connection,
    payload: BasicRunCreateRequest,
    user_id: str,
    entitlement_ctx: EntitlementContext,
) -> RunLaunchPreviewResponse:
    symbol = _normalize_basic_symbol_or_422(payload.symbol)
    validate_non_overlapping_windows_or_422(
        payload.train_start_date,
        payload.train_end_date,
        payload.backtest_start_date,
        payload.backtest_end_date,
    )
    if not capability_enabled(entitlement_ctx, "allow_basic_run", default=False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAPABILITY_FORBIDDEN",
                "plan_key": entitlement_ctx.plan_key,
                "limit_key": "allow_basic_run",
                "required_plan": "starter",
                "upgrade_hint": "Basic run is not available on your current plan.",
            },
        )
    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(payload.train_start_date, "train_start_date"),
        train_end=parse_ddmmyyyy_or_422(payload.train_end_date, "train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(payload.backtest_start_date, "backtest_start_date"),
        backtest_end=parse_ddmmyyyy_or_422(payload.backtest_end_date, "backtest_end_date"),
    )

    feature_plan_ui_spec = build_basic_feature_plan_ui_spec(payload.strategy_template)
    compiled_feature = compile_feature_plan_or_422("create", feature_plan_ui_spec)
    required_feature_groups = collect_required_source_groups_from_compiled_cards(list(compiled_feature["cards"]))
    if not required_feature_groups:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The basic template must produce at least one runtime source group")
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature["cards"]))
    label_spec = build_basic_label_spec(payload.prediction_target)
    compiled_label = compile_label_spec_or_422(label_spec)
    resolved_label_horizon_bars = _resolve_label_horizon_bars_or_422(
        horizon_bars_5m=int(compiled_label["horizon_bars"]),
        dataset_timeframe=str(payload.timeframe).strip(),
    )
    expected_model_objective = _expected_model_objective_for_label(str(compiled_label["output_format"]))

    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_datasets", limit_key="max_datasets")
    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_feature_sets", limit_key="max_feature_sets")
    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_label_sets", limit_key="max_label_sets")
    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_models", limit_key="max_models")
    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

    model_create_payload = SavedModelCreateRequest(
        name=build_basic_model_name(symbol, _humanize_key(payload.model_preset)),
        description=f"Basic preset {_humanize_key(payload.model_preset)} auto-generated model",
        model_type="LightGBM",
        objective=expected_model_objective,
        validation_strategy="walk_forward",
        preset_key=str(payload.model_preset),
        modeltrainer=build_basic_modeltrainer_preset(payload.model_preset),
    )
    normalized_model = _normalize_model_payload(model_create_payload, entitlement_ctx=entitlement_ctx)
    normalized_model["modeltrainer"]["optimizer_enabled"] = False
    normalized_model["modeltrainer"]["optimizer_max_runs"] = None
    normalized_model["modeltrainer"]["optimizer_seed"] = None

    dataset_id = str(uuid.uuid4())
    feature_set_id = str(uuid.uuid4())
    label_set_id = str(uuid.uuid4())
    model_id = str(uuid.uuid4())
    dataset_name = build_basic_dataset_name(symbol, payload.timeframe)
    feature_set_name = build_basic_feature_set_name(symbol, _humanize_key(payload.strategy_template))
    label_set_name = build_basic_label_set_name(symbol, _humanize_key(payload.prediction_target))
    dataset_row = {
        "id": dataset_id,
        "name": dataset_name,
        "provider": BASIC_PROVIDER,
        "market_type": BASIC_MARKET_TYPE,
        "symbol": symbol,
        "timeframe": payload.timeframe,
        "train_start_date": payload.train_start_date,
        "train_end_date": payload.train_end_date,
        "backtest_start_date": payload.backtest_start_date,
        "backtest_end_date": payload.backtest_end_date,
        "source_groups_json": list(BASIC_DEFAULT_SOURCE_GROUPS),
    }
    feature_set_row = {
        "id": feature_set_id,
        "name": feature_set_name,
        "feature_mode": str(compiled_feature["feature_mode"]),
        "feature_plan_ui_spec": dict(feature_plan_ui_spec),
        "feature_columns_json": list(compiled_feature["feature_columns"]),
        "required_source_groups_json": list(required_feature_groups),
        "canonical_plan_hash": str(compiled_feature["canonical_plan_hash"]),
        "max_lookback_bars": int(compiled_feature["max_lookback_bars"]),
        "schema_version": int(compiled_feature["schema_version"]),
        "op_catalog_version": int(compiled_feature["op_catalog_version"]),
        "canonical_plan_payload_json": dict(compiled_feature["canonical_plan_payload"]),
    }
    label_set_row = {
        "id": label_set_id,
        "name": label_set_name,
        "canonical_label_spec_json": dict(compiled_label["canonical_label_spec"]),
        "label_spec_hash": str(compiled_label["label_spec_hash"]),
        "objective": str(compiled_label["objective"]),
        "output_format": str(compiled_label["output_format"]),
        "target_column": str(compiled_label["target_column"]),
        "class_mapping_json": dict(compiled_label["class_mapping"]),
        "required_source_groups_json": list(compiled_label["required_source_groups"]),
        "horizon_bars": int(compiled_label["horizon_bars"]),
        "schema_version": int(compiled_label["schema_version"]),
        "label_engine_version": str(compiled_label["label_engine_version"]),
    }
    model_row = {
        "id": model_id,
        "name": model_create_payload.name,
        "model_type": normalized_model["model_type"],
        "objective": normalized_model["objective"],
        "validation_strategy": normalized_model["validation_strategy"],
    }
    feature_columns = list(compiled_feature["feature_columns"])
    policy = _build_default_policy(feature_columns)
    policy["modeltrainer"] = _build_modeltrainer_policy(
        base_policy=policy["modeltrainer"],
        modeltrainer_override=normalized_model["modeltrainer"],
        feature_columns=feature_columns,
    )
    policy["modeltrainer"]["primary_horizon_bars"] = int(resolved_label_horizon_bars)
    policy["modeltrainer"]["label_objective"] = str(compiled_label["objective"])
    policy["modeltrainer"]["label_output_format"] = str(compiled_label["output_format"])
    policy["modeltrainer"]["label_spec_hash"] = str(compiled_label["label_spec_hash"])
    policy["modeltrainer"]["optimizer_enabled"] = False
    policy["modeltrainer"]["optimizer_max_runs"] = None
    policy["modeltrainer"]["optimizer_seed"] = None
    policy["modeltrainer"]["shap_enabled"] = False
    execution_policy = _build_execution_policy_from_request(
        decision_payload=payload.decision.model_dump(mode="python"),
        paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
    )
    policy["decision"].update(dict(execution_policy["decision"]))
    policy["paperbroker"].update(dict(execution_policy["paperbroker"]))

    compiled_run_config = _build_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        policy=policy,
    )
    snapshot_config = _build_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        model_row=model_row,
        config_hash="generated_on_confirm",
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    for section in ("dataset", "feature_set", "label_set", "model"):
        snapshot_config[section]["generated_on_confirm"] = True
    train_rows = _estimate_rows(timeframe=payload.timeframe, start_date=payload.train_start_date, end_date=payload.train_end_date)
    backtest_rows = _estimate_rows(timeframe=payload.timeframe, start_date=payload.backtest_start_date, end_date=payload.backtest_end_date)
    return RunLaunchPreviewResponse(
        mode="basic",
        run_type="model",
        summary={
            "run_name": payload.run_name or None,
            "run_name_generated_on_confirm": not bool(str(payload.run_name or "").strip()),
            "notes": payload.notes or None,
            "symbol": symbol,
            "timeframe": str(payload.timeframe),
            "strategy_template": str(payload.strategy_template),
            "prediction_target": str(payload.prediction_target),
            "model_preset": str(payload.model_preset),
        },
        dataset={**snapshot_config["dataset"], "estimated_train_rows": train_rows, "estimated_backtest_rows": backtest_rows},
        feature_set={**snapshot_config["feature_set"], "canonical_plan_payload": dict(compiled_feature["canonical_plan_payload"])},
        label_set={**snapshot_config["label_set"], "label_spec": dict(label_spec)},
        model={**snapshot_config["model"], "model_preset_key": normalized_model["preset_key"], "modeltrainer": normalized_model["modeltrainer"]},
        strategy=None,
        execution=_preview_execution_from_payload(
            decision_payload=payload.decision.model_dump(mode="python"),
            paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
            policy=policy,
            notify_on_completion=bool(payload.notify_on_completion),
        ),
        config={"snapshot_config": snapshot_config, "compiled_config": compiled_run_config, "config_hash": None},
        validation=_preview_validation(),
        estimate_profile=_estimated_profile_response(
            rows_total=train_rows + backtest_rows,
            feature_count=len(feature_columns),
            max_lookback_bars=int(compiled_feature["max_lookback_bars"]),
            validation_strategy=str(normalized_model["validation_strategy"]),
            objective=str(normalized_model["objective"]),
        ),
    )


async def _build_basic_rule_based_run_launch_preview(
    *,
    conn: asyncpg.Connection,
    payload: BasicRuleBasedRunCreateRequest,
    user_id: str,
    entitlement_ctx: EntitlementContext,
) -> RunLaunchPreviewResponse:
    del user_id
    symbol = _normalize_basic_symbol_or_422(payload.symbol)
    validate_non_overlapping_windows_or_422(
        payload.train_start_date,
        payload.train_end_date,
        payload.backtest_start_date,
        payload.backtest_end_date,
    )
    if not capability_enabled(entitlement_ctx, "allow_basic_run", default=False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "CAPABILITY_FORBIDDEN",
                "plan_key": entitlement_ctx.plan_key,
                "limit_key": "allow_basic_run",
                "required_plan": "starter",
                "upgrade_hint": "Basic run is not available on your current plan.",
            },
        )
    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(payload.train_start_date, "train_start_date"),
        train_end=parse_ddmmyyyy_or_422(payload.train_end_date, "train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(payload.backtest_start_date, "backtest_start_date"),
        backtest_end=parse_ddmmyyyy_or_422(payload.backtest_end_date, "backtest_end_date"),
    )
    rule_template = build_basic_rule_based_template(payload.rule_template)
    feature_template_key = str(rule_template["feature_template"])
    feature_plan_ui_spec = build_basic_rule_based_template_feature_plan_ui_spec(payload.rule_template)
    compiled_feature = compile_feature_plan_or_422("create", feature_plan_ui_spec)
    required_feature_groups = collect_required_source_groups_from_compiled_cards(list(compiled_feature["cards"]))
    if not required_feature_groups:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The basic rule-based template must produce at least one runtime source group")
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature["cards"]))
    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_datasets", limit_key="max_datasets")
    await ensure_entity_create_allowed(conn, ctx=entitlement_ctx, table_name="saved_feature_sets", limit_key="max_feature_sets")
    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

    compiled_strategy = compile_strategy_or_422(
        feature_columns=list(compiled_feature["feature_columns"]),
        direction=str(rule_template["direction"]),
        entry_rules=[dict(item) for item in list(rule_template["entry_rules"])],
        exit_rules=[dict(item) for item in list(rule_template["exit_rules"])],
        max_entry_rules=int(get_required_limit_int(entitlement_ctx, "max_strategy_entry_rules")),
        max_exit_rules=int(get_required_limit_int(entitlement_ctx, "max_strategy_exit_rules")),
        max_conditions_per_rule=int(get_required_limit_int(entitlement_ctx, "max_strategy_conditions_per_rule")),
        max_total_conditions=int(get_required_limit_int(entitlement_ctx, "max_strategy_total_conditions")),
    )
    dataset_id = str(uuid.uuid4())
    feature_set_id = str(uuid.uuid4())
    strategy_snapshot_id = str(uuid.uuid4())
    dataset_name = build_basic_dataset_name(symbol, payload.timeframe)
    feature_set_name = build_basic_feature_set_name(symbol, _humanize_key(feature_template_key))
    strategy_snapshot_name = build_basic_rule_based_strategy_name(symbol, _humanize_key(payload.rule_template))
    dataset_row = {
        "id": dataset_id,
        "name": dataset_name,
        "provider": BASIC_PROVIDER,
        "market_type": BASIC_MARKET_TYPE,
        "symbol": symbol,
        "timeframe": payload.timeframe,
        "train_start_date": payload.train_start_date,
        "train_end_date": payload.train_end_date,
        "backtest_start_date": payload.backtest_start_date,
        "backtest_end_date": payload.backtest_end_date,
        "source_groups_json": list(BASIC_DEFAULT_SOURCE_GROUPS),
    }
    feature_set_row = {
        "id": feature_set_id,
        "name": feature_set_name,
        "feature_mode": str(compiled_feature["feature_mode"]),
        "feature_plan_ui_spec": dict(feature_plan_ui_spec),
        "feature_columns_json": list(compiled_feature["feature_columns"]),
        "required_source_groups_json": list(required_feature_groups),
        "canonical_plan_hash": str(compiled_feature["canonical_plan_hash"]),
        "max_lookback_bars": int(compiled_feature["max_lookback_bars"]),
        "schema_version": int(compiled_feature["schema_version"]),
        "op_catalog_version": int(compiled_feature["op_catalog_version"]),
        "canonical_plan_payload_json": dict(compiled_feature["canonical_plan_payload"]),
    }
    strategy_row = {
        "id": strategy_snapshot_id,
        "name": strategy_snapshot_name,
        "direction": str(compiled_strategy["direction"]),
        "required_features_json": list(compiled_strategy["required_features"]),
        "canonical_strategy_payload_json": dict(compiled_strategy["canonical_strategy_payload"]),
        "canonical_strategy_hash": str(compiled_strategy["canonical_strategy_hash"]),
        "schema_version": int(compiled_strategy["schema_version"]),
        "op_catalog_version": int(compiled_strategy["op_catalog_version"]),
    }
    execution_policy = _build_execution_policy_from_request(
        decision_payload=payload.decision.model_dump(mode="python"),
        paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
    )
    policy = {
        "modeltrainer": {},
        "decision": dict(execution_policy["decision"]),
        "paperbroker": dict(execution_policy["paperbroker"]),
    }
    compiled_run_config = _build_rule_based_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        policy=policy,
    )
    snapshot_config = _build_rule_based_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        config_hash="generated_on_confirm",
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    for section in ("dataset", "feature_set", "strategy"):
        snapshot_config[section]["generated_on_confirm"] = True
    train_rows = _estimate_rows(timeframe=payload.timeframe, start_date=payload.train_start_date, end_date=payload.train_end_date)
    backtest_rows = _estimate_rows(timeframe=payload.timeframe, start_date=payload.backtest_start_date, end_date=payload.backtest_end_date)
    return RunLaunchPreviewResponse(
        mode="basic_rule_based",
        run_type="rule_based",
        summary={
            "run_name": payload.run_name or None,
            "run_name_generated_on_confirm": not bool(str(payload.run_name or "").strip()),
            "notes": payload.notes or None,
            "symbol": symbol,
            "timeframe": str(payload.timeframe),
            "rule_template": str(payload.rule_template),
            "feature_template": feature_template_key,
        },
        dataset={**snapshot_config["dataset"], "estimated_train_rows": train_rows, "estimated_backtest_rows": backtest_rows},
        feature_set={**snapshot_config["feature_set"], "canonical_plan_payload": dict(compiled_feature["canonical_plan_payload"])},
        label_set=None,
        model=None,
        strategy={
            **snapshot_config["strategy"],
            "entry_rules": [dict(item) for item in list(rule_template["entry_rules"])],
            "exit_rules": [dict(item) for item in list(rule_template["exit_rules"])],
        },
        execution=_preview_execution_from_payload(
            decision_payload=payload.decision.model_dump(mode="python"),
            paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
            policy=policy,
            notify_on_completion=bool(payload.notify_on_completion),
        ),
        config={"snapshot_config": snapshot_config, "compiled_config": compiled_run_config, "config_hash": None},
        validation=_preview_validation(),
        estimate_profile=_estimated_profile_response(
            rows_total=train_rows + backtest_rows,
            feature_count=len(list(compiled_feature["feature_columns"])),
            max_lookback_bars=int(compiled_feature["max_lookback_bars"]),
            validation_strategy="rule_based",
            objective="rule_based",
        ),
    )


async def _create_run_with_connection(
    *,
    conn: asyncpg.Connection,
    payload: RunCreateRequest,
    user_id: str,
    run_id: Optional[str] = None,
    entitlement_ctx: Optional[EntitlementContext] = None,
) -> RunCreateResponse:
    resolved_run_id = str(run_id or uuid.uuid4())
    if entitlement_ctx is None:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=user_id, lock_user=True)

    dataset_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            provider,
            market_type,
            symbol,
            timeframe,
            train_start_date,
            train_end_date,
            backtest_start_date,
            backtest_end_date,
            source_groups_json,
            status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.dataset_id,
        user_id,
    )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if str(dataset_row["status"]) != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected dataset is not ready",
        )

    feature_set_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            feature_mode,
            feature_plan_ui_spec,
            canonical_plan_payload_json,
            canonical_plan_hash,
            max_lookback_bars,
            schema_version,
            op_catalog_version,
            feature_columns_json,
            required_source_groups_json,
            status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.feature_set_id,
        user_id,
    )
    if feature_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")
    if str(feature_set_row["status"]) != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected feature set is not ready",
        )

    label_set_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            label_spec_json,
            canonical_label_spec_json,
            label_spec_hash,
            objective,
            output_format,
            target_column,
            class_mapping_json,
            required_source_fields_json,
            required_source_groups_json,
            horizon_bars,
            schema_version,
            label_engine_version,
            status
        FROM saved_label_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.label_set_id,
        user_id,
    )
    if label_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")
    if str(label_set_row["status"]) != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected label set is not ready",
        )

    model_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            model_type,
            objective,
            validation_strategy,
            model_preset_key,
            modeltrainer_json,
            status
        FROM saved_models
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.model_id,
        user_id,
    )
    if model_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
    if str(model_row["status"]) != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected model is not ready",
        )
    resolved_label_horizon_bars = _resolve_label_horizon_bars_or_422(
        horizon_bars_5m=int(label_set_row["horizon_bars"]),
        dataset_timeframe=str(dataset_row["timeframe"]).strip(),
    )

    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(str(dataset_row["train_start_date"]), "saved_dataset.train_start_date"),
        train_end=parse_ddmmyyyy_or_422(str(dataset_row["train_end_date"]), "saved_dataset.train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(
            str(dataset_row["backtest_start_date"]),
            "saved_dataset.backtest_start_date",
        ),
        backtest_end=parse_ddmmyyyy_or_422(str(dataset_row["backtest_end_date"]), "saved_dataset.backtest_end_date"),
    )

    validate_non_overlapping_windows_or_422(
        str(dataset_row["train_start_date"]),
        str(dataset_row["train_end_date"]),
        str(dataset_row["backtest_start_date"]),
        str(dataset_row["backtest_end_date"]),
    )

    dataset_groups = _resolve_runtime_source_groups(
        dataset_row["source_groups_json"],
        field_name="saved_datasets.source_groups_json",
    )
    feature_groups = _resolve_runtime_source_groups(
        feature_set_row["required_source_groups_json"],
        field_name="saved_feature_sets.required_source_groups_json",
    )
    _assert_feature_dataset_compatibility(
        dataset_groups=dataset_groups,
        feature_groups=feature_groups,
    )
    label_groups = _resolve_runtime_source_groups(
        label_set_row["required_source_groups_json"],
        field_name="saved_label_sets.required_source_groups_json",
    )
    _assert_label_dataset_compatibility(
        dataset_groups=dataset_groups,
        label_groups=label_groups,
    )
    _assert_model_label_compatibility(
        model_objective=str(model_row["objective"]),
        label_output_format=str(label_set_row["output_format"]),
    )
    ensure_saved_model_usable_for_run(
        entitlement_ctx,
        model_type=str(model_row["model_type"]),
        model_preset_key=(
            str(model_row["model_preset_key"]) if model_row["model_preset_key"] is not None else None
        ),
    )

    compiled_feature_for_entitlement = compile_feature_plan_or_422(
        str(feature_set_row["feature_mode"]),
        parse_json_dict_strict(
            feature_set_row["feature_plan_ui_spec"],
            field_name="saved_feature_sets.feature_plan_ui_spec",
            subject_label="",
        ),
    )
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature_for_entitlement["cards"]))

    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="",
    )
    policy = _build_default_policy(feature_columns)
    modeltrainer_override = parse_json_dict_strict(
        model_row["modeltrainer_json"],
        field_name="saved_models.modeltrainer_json",
        subject_label="",
    )
    policy["modeltrainer"] = _build_modeltrainer_policy(
        base_policy=policy["modeltrainer"],
        modeltrainer_override=modeltrainer_override,
        feature_columns=feature_columns,
    )
    policy["modeltrainer"]["primary_horizon_bars"] = int(resolved_label_horizon_bars)
    policy["modeltrainer"]["label_objective"] = str(label_set_row["objective"])
    policy["modeltrainer"]["label_output_format"] = str(label_set_row["output_format"])
    policy["modeltrainer"]["label_spec_hash"] = str(label_set_row["label_spec_hash"])
    optimizer_policy = _resolve_optimizer_policy(
        payload.optimizer.model_dump(mode="python") if payload.optimizer is not None else None
    )
    ensure_optimizer_request_allowed(
        entitlement_ctx,
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
        requested_max_runs=optimizer_policy["optimizer_max_runs"],
    )
    shap_policy = _resolve_shap_policy(
        payload.shap.model_dump(mode="python") if payload.shap is not None else None
    )
    ensure_shap_request_allowed(
        entitlement_ctx,
        shap_enabled=bool(shap_policy["shap_enabled"]),
    )
    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)
    policy["modeltrainer"]["optimizer_enabled"] = bool(optimizer_policy["optimizer_enabled"])
    policy["modeltrainer"]["optimizer_max_runs"] = optimizer_policy["optimizer_max_runs"]
    policy["modeltrainer"]["optimizer_seed"] = optimizer_policy["optimizer_seed"]
    policy["modeltrainer"]["shap_enabled"] = _resolve_effective_shap_enabled(
        requested_shap_enabled=bool(shap_policy["shap_enabled"]),
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
    )

    decision_override = payload.decision.model_dump(mode="python")
    paperbroker_override = payload.paperbroker.model_dump(mode="python")
    execution_policy = _build_execution_policy_from_request(
        decision_payload=decision_override,
        paperbroker_payload=paperbroker_override,
    )
    policy["decision"].update(dict(execution_policy["decision"]))
    policy["paperbroker"].update(dict(execution_policy["paperbroker"]))

    compiled_run_config = _build_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        policy=policy,
    )
    config_hash = build_compiled_config_hash(compiled_run_config)
    compiled_blob, compiled_encoding = compress_compiled_run_config(compiled_run_config)
    snapshot_config = _build_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        label_set_row=label_set_row,
        resolved_label_horizon_bars=resolved_label_horizon_bars,
        model_row=model_row,
        config_hash=config_hash,
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    artifact_retention_days = get_required_limit_int(entitlement_ctx, "artifact_retention_days")

    dispatch_id = str(uuid.uuid4())
    dispatch_message = RunDispatchMessage(
        dispatch_id=dispatch_id,
        run_id=resolved_run_id,
        user_id=user_id,
        config_hash=config_hash,
        created_at=utc_now_iso(),
    )
    dispatch_payload = dispatch_message.model_dump(mode="python")

    run_name = _resolve_run_name(
        payload_name=payload.run_name,
        dataset_name=str(dataset_row["name"]),
        symbol=str(dataset_row["symbol"]),
    )
    notes_value = str(payload.notes or "").strip() or None

    await conn.execute(
        """
        INSERT INTO runs (
            id,
            user_id,
            run_name,
            notes,
            run_type,
            dataset_id,
            feature_set_id,
            label_set_id,
            model_id,
            strategy_id,
            dataset_snapshot_id,
            dataset_snapshot_name,
            feature_set_snapshot_id,
            feature_set_snapshot_name,
            label_set_snapshot_id,
            label_set_snapshot_name,
            model_snapshot_id,
            model_snapshot_name,
            strategy_snapshot_id,
            strategy_snapshot_name,
            notify_on_completion,
            plan_key_at_creation,
            entitlement_snapshot_json,
            limits_snapshot_json,
            usage_run_reservation_id,
            usage_optimizer_reservation_id,
            artifact_retention_days_at_creation,
            status,
            current_step,
            progress_pct,
            last_event_sequence,
            display_message,
            symbol,
            timeframe
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3,
            $4,
            'model',
            $5::uuid,
            $6::uuid,
            $7::uuid,
            $8::uuid,
            NULL,
            $9::uuid,
            $10,
            $11::uuid,
            $12,
            $13::uuid,
            $14,
            $15::uuid,
            $16,
            NULL,
            NULL,
            $17,
            $18,
            $19::jsonb,
            $20::jsonb,
            NULL,
            NULL,
            $21,
            'queued',
            'queued',
            0,
            1,
            'Queued',
            $22,
            $23
        )
        """,
        resolved_run_id,
        user_id,
        run_name,
        notes_value,
        str(dataset_row["id"]),
        str(feature_set_row["id"]),
        str(label_set_row["id"]),
        str(model_row["id"]),
        str(dataset_row["id"]),
        str(dataset_row["name"]),
        str(feature_set_row["id"]),
        str(feature_set_row["name"]),
        str(label_set_row["id"]),
        str(label_set_row["name"]),
        str(model_row["id"]),
        str(model_row["name"]),
        bool(payload.notify_on_completion),
        entitlement_ctx.plan_key,
        json.dumps(
            {
                "plan_key": entitlement_ctx.plan_key,
                "plan_name": entitlement_ctx.plan_name,
                "capabilities": dict(entitlement_ctx.capabilities),
            },
            ensure_ascii=True,
        ),
        json.dumps(dict(entitlement_ctx.limits), ensure_ascii=True),
        int(artifact_retention_days),
        str(dataset_row["symbol"]).upper().strip(),
        str(dataset_row["timeframe"]).strip(),
    )

    run_reservation_id = await reserve_usage(
        conn,
        user_id=user_id,
        metric_key="runs",
        amount=1,
        run_id=resolved_run_id,
        source="run_create",
        period_utc=entitlement_ctx.current_period_utc,
        metadata={"plan_key": entitlement_ctx.plan_key},
    )
    optimizer_reservation_id: Optional[str] = None
    if bool(optimizer_policy["optimizer_enabled"]) and optimizer_policy["optimizer_max_runs"] is not None:
        optimizer_reservation_id = await reserve_usage(
            conn,
            user_id=user_id,
            metric_key="optimizer_trials",
            amount=int(optimizer_policy["optimizer_max_runs"]),
            run_id=resolved_run_id,
            source="run_create_optimizer",
            period_utc=entitlement_ctx.current_period_utc,
            metadata={
                "plan_key": entitlement_ctx.plan_key,
                "requested_runs": int(optimizer_policy["optimizer_max_runs"]),
            },
        )

    await conn.execute(
        """
        UPDATE runs
        SET usage_run_reservation_id = $2::uuid,
            usage_optimizer_reservation_id = $3::uuid,
            updated_at = NOW()
        WHERE id = $1::uuid
        """,
        resolved_run_id,
        run_reservation_id,
        optimizer_reservation_id,
    )

    await conn.execute(
        """
        INSERT INTO run_configs (
            run_id,
            config_json,
            config_hash,
            canonical_plan_hash,
            label_spec_hash,
            compiled_run_config,
            compiled_encoding,
            schema_version,
            op_catalog_version
        )
        VALUES (
            $1::uuid,
            $2::jsonb,
            $3,
            $4,
            $5,
            $6,
            $7,
            $8,
            $9
        )
        """,
        resolved_run_id,
        json.dumps(snapshot_config, ensure_ascii=True),
        config_hash,
        str(feature_set_row["canonical_plan_hash"]),
        str(label_set_row["label_spec_hash"]),
        compiled_blob,
        compiled_encoding,
        int(feature_set_row["schema_version"]),
        int(feature_set_row["op_catalog_version"]),
    )
    await conn.execute(
        """
        INSERT INTO dispatch_outbox (
            id,
            run_id,
            user_id,
            dispatch_payload_json,
            status,
            publish_attempts
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4::jsonb,
            'pending',
            0
        )
        """,
        dispatch_id,
        resolved_run_id,
        user_id,
        json.dumps(dispatch_payload, ensure_ascii=True),
    )
    await conn.execute(
        """
        INSERT INTO run_events (
            event_id,
            event_sequence,
            run_id,
            user_id,
            status,
            event_type,
            step,
            message,
            progress_pct
        )
        VALUES (
            $1,
            $2,
            $3::uuid,
            $4::uuid,
            'queued',
            'queued',
            'queued',
            'Queued',
            0
        )
        """,
        str(uuid.uuid4()),
        1,
        resolved_run_id,
        user_id,
    )
    return RunCreateResponse(run_id=resolved_run_id, status="queued")


async def _create_rule_based_run_with_connection(
    *,
    conn: asyncpg.Connection,
    payload: RuleBasedRunCreateRequest,
    user_id: str,
    run_id: Optional[str] = None,
    entitlement_ctx: Optional[EntitlementContext] = None,
) -> RunCreateResponse:
    resolved_run_id = str(run_id or uuid.uuid4())
    if entitlement_ctx is None:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=user_id, lock_user=True)

    strategy_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            dataset_id,
            feature_set_id,
            timeframe,
            direction,
            entry_rules_json,
            exit_rules_json,
            required_features_json,
            canonical_strategy_payload_json,
            canonical_strategy_hash,
            schema_version,
            op_catalog_version,
            status
        FROM saved_strategies
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        payload.strategy_id,
        user_id,
    )
    if strategy_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")
    if str(strategy_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected strategy is not ready",
        )

    dataset_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            provider,
            market_type,
            symbol,
            timeframe,
            train_start_date,
            train_end_date,
            backtest_start_date,
            backtest_end_date,
            source_groups_json,
            status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        strategy_row["dataset_id"],
        user_id,
    )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy dataset not found")
    if str(dataset_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Strategy dataset is not ready")

    feature_set_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            feature_mode,
            feature_plan_ui_spec,
            canonical_plan_payload_json,
            canonical_plan_hash,
            max_lookback_bars,
            schema_version,
            op_catalog_version,
            feature_columns_json,
            required_source_groups_json,
            status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        strategy_row["feature_set_id"],
        user_id,
    )
    if feature_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy feature set not found")
    if str(feature_set_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Strategy feature set is not ready",
        )

    ensure_dataset_window_limits(
        entitlement_ctx,
        train_start=parse_ddmmyyyy_or_422(str(dataset_row["train_start_date"]), "saved_dataset.train_start_date"),
        train_end=parse_ddmmyyyy_or_422(str(dataset_row["train_end_date"]), "saved_dataset.train_end_date"),
        backtest_start=parse_ddmmyyyy_or_422(
            str(dataset_row["backtest_start_date"]),
            "saved_dataset.backtest_start_date",
        ),
        backtest_end=parse_ddmmyyyy_or_422(str(dataset_row["backtest_end_date"]), "saved_dataset.backtest_end_date"),
    )
    validate_non_overlapping_windows_or_422(
        str(dataset_row["train_start_date"]),
        str(dataset_row["train_end_date"]),
        str(dataset_row["backtest_start_date"]),
        str(dataset_row["backtest_end_date"]),
    )

    dataset_groups = _resolve_runtime_source_groups(
        dataset_row["source_groups_json"],
        field_name="saved_datasets.source_groups_json",
    )
    feature_groups = _resolve_runtime_source_groups(
        feature_set_row["required_source_groups_json"],
        field_name="saved_feature_sets.required_source_groups_json",
    )
    _assert_feature_dataset_compatibility(dataset_groups=dataset_groups, feature_groups=feature_groups)

    compiled_feature_for_entitlement = compile_feature_plan_or_422(
        str(feature_set_row["feature_mode"]),
        parse_json_dict_strict(
            feature_set_row["feature_plan_ui_spec"],
            field_name="saved_feature_sets.feature_plan_ui_spec",
            subject_label="",
        ),
    )
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature_for_entitlement["cards"]))

    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="",
    )
    required_features = parse_json_list_strict(
        strategy_row["required_features_json"],
        field_name="saved_strategies.required_features_json",
        subject_label="",
    )
    missing_features = [feature for feature in required_features if feature not in set(feature_columns)]
    if missing_features:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Strategy required_features are not compatible with the selected feature set",
                "missing_features": missing_features,
            },
        )

    await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
    ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

    execution_policy = _build_execution_policy_from_request(
        decision_payload=payload.decision.model_dump(mode="python"),
        paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
    )
    policy = {
        "modeltrainer": {},
        "decision": dict(execution_policy["decision"]),
        "paperbroker": dict(execution_policy["paperbroker"]),
    }

    compiled_run_config = _build_rule_based_compiled_run_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        policy=policy,
    )
    config_hash = build_compiled_config_hash(compiled_run_config)
    compiled_blob, compiled_encoding = compress_compiled_run_config(compiled_run_config)

    snapshot_config = _build_rule_based_snapshot_config(
        dataset_row=dataset_row,
        feature_set_row=feature_set_row,
        strategy_row=strategy_row,
        config_hash=config_hash,
        policy=policy,
    )
    snapshot_config["plan"] = {
        "plan_key": entitlement_ctx.plan_key,
        "plan_name": entitlement_ctx.plan_name,
        "limits": dict(entitlement_ctx.limits),
        "capabilities": dict(entitlement_ctx.capabilities),
    }
    snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
    artifact_retention_days = get_required_limit_int(entitlement_ctx, "artifact_retention_days")

    dispatch_id = str(uuid.uuid4())
    dispatch_message = RunDispatchMessage(
        dispatch_id=dispatch_id,
        run_id=resolved_run_id,
        user_id=user_id,
        config_hash=config_hash,
        created_at=utc_now_iso(),
    )
    dispatch_payload = dispatch_message.model_dump(mode="python")

    run_name = _resolve_run_name(
        payload_name=payload.run_name,
        dataset_name=str(dataset_row["name"]),
        symbol=str(dataset_row["symbol"]),
    )
    notes_value = str(payload.notes or "").strip() or None

    await conn.execute(
        """
        INSERT INTO runs (
            id,
            user_id,
            run_name,
            notes,
            run_type,
            dataset_id,
            feature_set_id,
            label_set_id,
            model_id,
            strategy_id,
            dataset_snapshot_id,
            dataset_snapshot_name,
            feature_set_snapshot_id,
            feature_set_snapshot_name,
            label_set_snapshot_id,
            label_set_snapshot_name,
            model_snapshot_id,
            model_snapshot_name,
            strategy_snapshot_id,
            strategy_snapshot_name,
            notify_on_completion,
            plan_key_at_creation,
            entitlement_snapshot_json,
            limits_snapshot_json,
            usage_run_reservation_id,
            usage_optimizer_reservation_id,
            artifact_retention_days_at_creation,
            status,
            current_step,
            progress_pct,
            last_event_sequence,
            display_message,
            symbol,
            timeframe
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3,
            $4,
            'rule_based',
            $5::uuid,
            $6::uuid,
            NULL,
            NULL,
            $7::uuid,
            $8::uuid,
            $9,
            $10::uuid,
            $11,
            NULL,
            NULL,
            NULL,
            NULL,
            $12::uuid,
            $13,
            $14,
            $15,
            $16::jsonb,
            $17::jsonb,
            NULL,
            NULL,
            $18,
            'queued',
            'queued',
            0,
            1,
            'Queued',
            $19,
            $20
        )
        """,
        resolved_run_id,
        user_id,
        run_name,
        notes_value,
        str(dataset_row["id"]),
        str(feature_set_row["id"]),
        str(strategy_row["id"]),
        str(dataset_row["id"]),
        str(dataset_row["name"]),
        str(feature_set_row["id"]),
        str(feature_set_row["name"]),
        str(strategy_row["id"]),
        str(strategy_row["name"]),
        bool(payload.notify_on_completion),
        entitlement_ctx.plan_key,
        json.dumps(
            {
                "plan_key": entitlement_ctx.plan_key,
                "plan_name": entitlement_ctx.plan_name,
                "capabilities": dict(entitlement_ctx.capabilities),
            },
            ensure_ascii=True,
        ),
        json.dumps(dict(entitlement_ctx.limits), ensure_ascii=True),
        int(artifact_retention_days),
        str(dataset_row["symbol"]).upper().strip(),
        str(dataset_row["timeframe"]).strip(),
    )

    run_reservation_id = await reserve_usage(
        conn,
        user_id=user_id,
        metric_key="runs",
        amount=1,
        run_id=resolved_run_id,
        source="run_create_rule_based",
        period_utc=entitlement_ctx.current_period_utc,
        metadata={"plan_key": entitlement_ctx.plan_key},
    )
    await conn.execute(
        """
        UPDATE runs
        SET usage_run_reservation_id = $2::uuid,
            usage_optimizer_reservation_id = NULL,
            updated_at = NOW()
        WHERE id = $1::uuid
        """,
        resolved_run_id,
        run_reservation_id,
    )

    await conn.execute(
        """
        INSERT INTO run_configs (
            run_id,
            config_json,
            config_hash,
            canonical_plan_hash,
            label_spec_hash,
            compiled_run_config,
            compiled_encoding,
            schema_version,
            op_catalog_version
        )
        VALUES (
            $1::uuid,
            $2::jsonb,
            $3,
            $4,
            NULL,
            $5,
            $6,
            $7,
            $8
        )
        """,
        resolved_run_id,
        json.dumps(snapshot_config, ensure_ascii=True),
        config_hash,
        str(feature_set_row["canonical_plan_hash"]),
        compiled_blob,
        compiled_encoding,
        int(feature_set_row["schema_version"]),
        int(feature_set_row["op_catalog_version"]),
    )
    await conn.execute(
        """
        INSERT INTO dispatch_outbox (
            id,
            run_id,
            user_id,
            dispatch_payload_json,
            status,
            publish_attempts
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4::jsonb,
            'pending',
            0
        )
        """,
        dispatch_id,
        resolved_run_id,
        user_id,
        json.dumps(dispatch_payload, ensure_ascii=True),
    )
    await conn.execute(
        """
        INSERT INTO run_events (
            event_id,
            event_sequence,
            run_id,
            user_id,
            status,
            event_type,
            step,
            message,
            progress_pct
        )
        VALUES (
            $1,
            $2,
            $3::uuid,
            $4::uuid,
            'queued',
            'queued',
            'queued',
            'Queued',
            0
        )
        """,
        str(uuid.uuid4()),
        1,
        resolved_run_id,
        user_id,
    )
    return RunCreateResponse(run_id=resolved_run_id, status="queued")


@router.post("/compile-preview", response_model=RunCompilePreviewResponse)
async def compile_preview(
    payload: RunCompilePreviewRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
    compiled = compile_feature_plan_or_422(payload.feature_mode, payload.feature_plan_ui_spec)
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled["cards"]))
    return RunCompilePreviewResponse(
        feature_mode=str(compiled["feature_mode"]),
        schema_version=int(FEATURE_SCHEMA_VERSION),
        op_catalog_version=int(FEATURE_OP_CATALOG_VERSION),
        canonical_plan_hash=str(compiled["canonical_plan_hash"]),
        max_lookback_bars=int(compiled["max_lookback_bars"]),
        feature_columns=list(compiled["feature_columns"]),
        cards=list(compiled["cards"]),
    )


@router.post("/estimate-profile", response_model=RunEstimateProfileResponse)
async def estimate_run_profile(
    payload: RunEstimateProfileRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        dataset_row = await conn.fetchrow(
            """
            SELECT
                id,
                user_id,
                timeframe,
                source_groups_json,
                estimated_train_rows,
                estimated_backtest_rows,
                status
            FROM saved_datasets
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            payload.dataset_id,
            current_user.id,
        )
        if dataset_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
        if str(dataset_row["status"]) != "ready":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The selected dataset is not ready",
            )

        feature_set_row = await conn.fetchrow(
            """
            SELECT
                id,
                user_id,
                max_lookback_bars,
                feature_columns_json,
                required_source_groups_json,
                status
            FROM saved_feature_sets
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            payload.feature_set_id,
            current_user.id,
        )
        if feature_set_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")
        if str(feature_set_row["status"]) != "ready":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The selected feature set is not ready",
            )

        label_set_row = await conn.fetchrow(
            """
            SELECT
                id,
                user_id,
                horizon_bars,
                output_format,
                required_source_groups_json,
                status
            FROM saved_label_sets
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            payload.label_set_id,
            current_user.id,
        )
        if label_set_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")
        if str(label_set_row["status"]) != "ready":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The selected label set is not ready",
            )

        model_row = await conn.fetchrow(
            """
            SELECT
                id,
                user_id,
                objective,
                validation_strategy,
                status
            FROM saved_models
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            payload.model_id,
            current_user.id,
        )
        if model_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
        if str(model_row["status"]) != "ready":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The selected model is not ready",
            )

    _resolve_label_horizon_bars_or_422(
        horizon_bars_5m=int(label_set_row["horizon_bars"]),
        dataset_timeframe=str(dataset_row["timeframe"]).strip(),
    )

    dataset_groups = _resolve_runtime_source_groups(
        dataset_row["source_groups_json"],
        field_name="saved_datasets.source_groups_json",
    )
    feature_groups = _resolve_runtime_source_groups(
        feature_set_row["required_source_groups_json"],
        field_name="saved_feature_sets.required_source_groups_json",
    )
    _assert_feature_dataset_compatibility(
        dataset_groups=dataset_groups,
        feature_groups=feature_groups,
    )
    label_groups = _resolve_runtime_source_groups(
        label_set_row["required_source_groups_json"],
        field_name="saved_label_sets.required_source_groups_json",
    )
    _assert_label_dataset_compatibility(
        dataset_groups=dataset_groups,
        label_groups=label_groups,
    )
    _assert_model_label_compatibility(
        model_objective=str(model_row["objective"]),
        label_output_format=str(label_set_row["output_format"]),
    )

    optimizer_policy = _resolve_optimizer_policy(
        payload.optimizer.model_dump(mode="python") if payload.optimizer is not None else None
    )
    shap_policy = _resolve_shap_policy(
        payload.shap.model_dump(mode="python") if payload.shap is not None else None
    )
    effective_shap_enabled = _resolve_effective_shap_enabled(
        requested_shap_enabled=bool(shap_policy["shap_enabled"]),
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
    )

    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="",
    )
    rows_total = int(dataset_row["estimated_train_rows"] or 0) + int(dataset_row["estimated_backtest_rows"] or 0)

    estimated = _compute_estimated_run_profile(
        rows_total=rows_total,
        feature_count=len(feature_columns),
        max_lookback_bars=int(feature_set_row["max_lookback_bars"] or 0),
        validation_strategy=str(model_row["validation_strategy"] or ""),
        objective=str(model_row["objective"] or ""),
        optimizer_enabled=bool(optimizer_policy["optimizer_enabled"]),
        optimizer_max_runs=optimizer_policy["optimizer_max_runs"],
        shap_enabled=effective_shap_enabled,
    )
    return RunEstimateProfileResponse(**estimated)


@router.get("/basic/options", response_model=BasicRunOptionsResponse)
async def get_basic_run_options(current_user=Depends(get_current_user)):
    del current_user
    return BasicRunOptionsResponse(**build_basic_options_payload())


@router.post("/preview", response_model=RunLaunchPreviewResponse)
async def preview_run_launch(
    payload: RunCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        if not capability_enabled(entitlement_ctx, "allow_advanced_run", default=False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "CAPABILITY_FORBIDDEN",
                    "plan_key": entitlement_ctx.plan_key,
                    "limit_key": "allow_advanced_run",
                    "required_plan": "starter",
                    "upgrade_hint": "Advanced run is not available on your current plan.",
                },
            )
        return await _build_advanced_run_launch_preview(
            conn=conn,
            payload=payload,
            user_id=current_user.id,
            entitlement_ctx=entitlement_ctx,
        )


@router.post("/rule-based/preview", response_model=RunLaunchPreviewResponse)
async def preview_rule_based_run_launch(
    payload: RuleBasedRunCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        if not capability_enabled(entitlement_ctx, "allow_rule_based_run", default=False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "CAPABILITY_FORBIDDEN",
                    "plan_key": entitlement_ctx.plan_key,
                    "limit_key": "allow_rule_based_run",
                    "required_plan": "starter",
                    "upgrade_hint": "Rule-based run is not available on your current plan.",
                },
            )
        return await _build_rule_based_run_launch_preview(
            conn=conn,
            payload=payload,
            user_id=current_user.id,
            entitlement_ctx=entitlement_ctx,
        )


@router.post("/basic/preview", response_model=RunLaunchPreviewResponse)
async def preview_basic_run_launch(
    payload: BasicRunCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        return await _build_basic_model_run_launch_preview(
            conn=conn,
            payload=payload,
            user_id=current_user.id,
            entitlement_ctx=entitlement_ctx,
        )


@router.post("/basic/rule-based/preview", response_model=RunLaunchPreviewResponse)
async def preview_basic_rule_based_run_launch(
    payload: BasicRuleBasedRunCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        return await _build_basic_rule_based_run_launch_preview(
            conn=conn,
            payload=payload,
            user_id=current_user.id,
            entitlement_ctx=entitlement_ctx,
        )


@router.post("/basic", response_model=RunCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_basic_run(
    payload: BasicRunCreateRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket=RUN_IDEMPOTENCY_ENDPOINT_BASIC,
        limit_per_minute=RUN_CREATE_RATE_LIMIT_PER_MINUTE,
    )
    normalized_idempotency_key = normalize_idempotency_key(idempotency_key)
    request_hash = ""
    if normalized_idempotency_key:
        request_hash = build_request_hash(payload.model_dump(mode="python"))

    symbol = _normalize_basic_symbol_or_422(payload.symbol)
    validate_non_overlapping_windows_or_422(
        payload.train_start_date,
        payload.train_end_date,
        payload.backtest_start_date,
        payload.backtest_end_date,
    )

    feature_plan_ui_spec = build_basic_feature_plan_ui_spec(payload.strategy_template)
    compiled_feature = compile_feature_plan_or_422(
        "create",
        feature_plan_ui_spec,
    )
    required_feature_groups = collect_required_source_groups_from_compiled_cards(list(compiled_feature["cards"]))
    if not required_feature_groups:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The basic template must produce at least one runtime source group",
        )

    label_spec = build_basic_label_spec(payload.prediction_target)
    compiled_label = compile_label_spec_or_422(label_spec)
    expected_model_objective = _expected_model_objective_for_label(str(compiled_label["output_format"]))

    model_name = build_basic_model_name(symbol, _humanize_key(payload.model_preset))
    model_create_payload = SavedModelCreateRequest(
        name=model_name,
        description=f"Basic preset {_humanize_key(payload.model_preset)} auto-generated model",
        model_type="LightGBM",
        objective=expected_model_objective,
        validation_strategy="walk_forward",
        preset_key=str(payload.model_preset),
        modeltrainer=build_basic_modeltrainer_preset(payload.model_preset),
    )

    dataset_id = str(uuid.uuid4())
    feature_set_id = str(uuid.uuid4())
    label_set_id = str(uuid.uuid4())
    model_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    async with pool.acquire() as conn:
        async with conn.transaction():
            if normalized_idempotency_key is not None:
                decision = await check_or_begin_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_BASIC,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                )
                if decision.action == "replay":
                    return _replay_run_create_response_or_500(decision.response_payload)

            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            if not capability_enabled(entitlement_ctx, "allow_basic_run", default=False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "CAPABILITY_FORBIDDEN",
                        "plan_key": entitlement_ctx.plan_key,
                        "limit_key": "allow_basic_run",
                        "required_plan": "starter",
                        "upgrade_hint": "Basic run is not available on your current plan.",
                    },
                )
            ensure_dataset_window_limits(
                entitlement_ctx,
                train_start=parse_ddmmyyyy_or_422(payload.train_start_date, "train_start_date"),
                train_end=parse_ddmmyyyy_or_422(payload.train_end_date, "train_end_date"),
                backtest_start=parse_ddmmyyyy_or_422(payload.backtest_start_date, "backtest_start_date"),
                backtest_end=parse_ddmmyyyy_or_422(payload.backtest_end_date, "backtest_end_date"),
            )
            ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature["cards"]))
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_datasets",
                limit_key="max_datasets",
            )
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_feature_sets",
                limit_key="max_feature_sets",
            )
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_label_sets",
                limit_key="max_label_sets",
            )
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_models",
                limit_key="max_models",
            )
            normalized_model = _normalize_model_payload(model_create_payload, entitlement_ctx=entitlement_ctx)
            normalized_model["modeltrainer"]["optimizer_enabled"] = False
            normalized_model["modeltrainer"]["optimizer_max_runs"] = None
            normalized_model["modeltrainer"]["optimizer_seed"] = None

            await conn.execute(
                """
                INSERT INTO saved_datasets (
                    id,
                    user_id,
                    name,
                    provider,
                    market_type,
                    symbol,
                    timeframe,
                    train_start_date,
                    train_end_date,
                    backtest_start_date,
                    backtest_end_date,
                    data_inputs_json,
                    source_groups_json,
                    estimated_train_rows,
                    estimated_backtest_rows,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5,
                    $6,
                    $7,
                    $8,
                    $9,
                    $10,
                    $11,
                    $12::jsonb,
                    $13::jsonb,
                    $14,
                    $15,
                    'ready'
                )
                """,
                dataset_id,
                current_user.id,
                build_basic_dataset_name(symbol, payload.timeframe),
                BASIC_PROVIDER,
                BASIC_MARKET_TYPE,
                symbol,
                payload.timeframe,
                payload.train_start_date,
                payload.train_end_date,
                payload.backtest_start_date,
                payload.backtest_end_date,
                json.dumps(BASIC_DEFAULT_DATA_SOURCES, ensure_ascii=True),
                json.dumps(BASIC_DEFAULT_SOURCE_GROUPS, ensure_ascii=True),
                _estimate_rows(
                    timeframe=payload.timeframe,
                    start_date=payload.train_start_date,
                    end_date=payload.train_end_date,
                ),
                _estimate_rows(
                    timeframe=payload.timeframe,
                    start_date=payload.backtest_start_date,
                    end_date=payload.backtest_end_date,
                ),
            )

            await conn.execute(
                """
                INSERT INTO saved_feature_sets (
                    id,
                    user_id,
                    name,
                    description,
                    feature_mode,
                    feature_plan_ui_spec,
                    canonical_plan_payload_json,
                    canonical_plan_hash,
                    max_lookback_bars,
                    schema_version,
                    op_catalog_version,
                    feature_columns_json,
                    required_source_groups_json,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5,
                    $6::jsonb,
                    $7::jsonb,
                    $8,
                    $9,
                    $10,
                    $11,
                    $12::jsonb,
                    $13::jsonb,
                    'ready'
                )
                """,
                feature_set_id,
                current_user.id,
                build_basic_feature_set_name(symbol, _humanize_key(payload.strategy_template)),
                f"Basic strategy template {_humanize_key(payload.strategy_template)}",
                str(compiled_feature["feature_mode"]),
                json.dumps(feature_plan_ui_spec, ensure_ascii=True),
                json.dumps(dict(compiled_feature["canonical_plan_payload"]), ensure_ascii=True),
                str(compiled_feature["canonical_plan_hash"]),
                int(compiled_feature["max_lookback_bars"]),
                int(compiled_feature["schema_version"]),
                int(compiled_feature["op_catalog_version"]),
                json.dumps(list(compiled_feature["feature_columns"]), ensure_ascii=True),
                json.dumps(required_feature_groups, ensure_ascii=True),
            )

            await conn.execute(
                """
                INSERT INTO saved_label_sets (
                    id,
                    user_id,
                    name,
                    description,
                    label_spec_json,
                    canonical_label_spec_json,
                    label_spec_hash,
                    objective,
                    output_format,
                    target_column,
                    class_mapping_json,
                    required_source_fields_json,
                    required_source_groups_json,
                    horizon_bars,
                    schema_version,
                    label_engine_version,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5::jsonb,
                    $6::jsonb,
                    $7,
                    $8,
                    $9,
                    $10,
                    $11::jsonb,
                    $12::jsonb,
                    $13::jsonb,
                    $14,
                    $15,
                    $16,
                    'ready'
                )
                """,
                label_set_id,
                current_user.id,
                build_basic_label_set_name(symbol, _humanize_key(payload.prediction_target)),
                f"Basic prediction target {_humanize_key(payload.prediction_target)}",
                json.dumps(label_spec, ensure_ascii=True),
                json.dumps(dict(compiled_label["canonical_label_spec"]), ensure_ascii=True),
                str(compiled_label["label_spec_hash"]),
                str(compiled_label["objective"]),
                str(compiled_label["output_format"]),
                str(compiled_label["target_column"]),
                json.dumps(dict(compiled_label["class_mapping"]), ensure_ascii=True),
                json.dumps(list(compiled_label["required_source_fields"]), ensure_ascii=True),
                json.dumps(list(compiled_label["required_source_groups"]), ensure_ascii=True),
                int(compiled_label["horizon_bars"]),
                int(compiled_label["schema_version"]),
                str(compiled_label["label_engine_version"]),
            )

            await conn.execute(
                """
                INSERT INTO saved_models (
                    id,
                    user_id,
                    name,
                    description,
                    model_type,
                    objective,
                    validation_strategy,
                    model_preset_key,
                    modeltrainer_json,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5,
                    $6,
                    $7,
                    $8,
                    $9::jsonb,
                    'ready'
                )
                """,
                model_id,
                current_user.id,
                model_create_payload.name,
                model_create_payload.description,
                normalized_model["model_type"],
                normalized_model["objective"],
                normalized_model["validation_strategy"],
                normalized_model["preset_key"],
                json.dumps(normalized_model["modeltrainer"], ensure_ascii=True),
            )

            run_payload = RunCreateRequest(
                run_name=payload.run_name,
                notes=payload.notes,
                dataset_id=dataset_id,
                feature_set_id=feature_set_id,
                label_set_id=label_set_id,
                model_id=model_id,
                decision=payload.decision.model_dump(mode="python"),
                paperbroker=payload.paperbroker.model_dump(mode="python"),
                notify_on_completion=payload.notify_on_completion,
            )
            run_response = await _create_run_with_connection(
                conn=conn,
                payload=run_payload,
                user_id=current_user.id,
                run_id=run_id,
                entitlement_ctx=entitlement_ctx,
            )
            if normalized_idempotency_key is not None:
                await finalize_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_BASIC,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                    response_payload=run_response.model_dump(mode="python"),
                    response_status_code=status.HTTP_201_CREATED,
                )
            return run_response


@router.post("/basic/rule-based", response_model=RunCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_basic_rule_based_run(
    payload: BasicRuleBasedRunCreateRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket=RUN_IDEMPOTENCY_ENDPOINT_BASIC_RULE_BASED,
        limit_per_minute=RUN_CREATE_RATE_LIMIT_PER_MINUTE,
    )
    normalized_idempotency_key = normalize_idempotency_key(idempotency_key)
    request_hash = ""
    if normalized_idempotency_key:
        request_hash = build_request_hash(payload.model_dump(mode="python"))

    symbol = _normalize_basic_symbol_or_422(payload.symbol)
    validate_non_overlapping_windows_or_422(
        payload.train_start_date,
        payload.train_end_date,
        payload.backtest_start_date,
        payload.backtest_end_date,
    )

    rule_template = build_basic_rule_based_template(payload.rule_template)
    feature_template_key = str(rule_template["feature_template"])
    feature_plan_ui_spec = build_basic_rule_based_template_feature_plan_ui_spec(payload.rule_template)
    compiled_feature = compile_feature_plan_or_422(
        "create",
        feature_plan_ui_spec,
    )
    required_feature_groups = collect_required_source_groups_from_compiled_cards(list(compiled_feature["cards"]))
    if not required_feature_groups:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The basic rule-based template must produce at least one runtime source group",
        )

    dataset_id = str(uuid.uuid4())
    feature_set_id = str(uuid.uuid4())
    strategy_snapshot_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    async with pool.acquire() as conn:
        async with conn.transaction():
            if normalized_idempotency_key is not None:
                decision = await check_or_begin_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_BASIC_RULE_BASED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                )
                if decision.action == "replay":
                    return _replay_run_create_response_or_500(decision.response_payload)

            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            if not capability_enabled(entitlement_ctx, "allow_basic_run", default=False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "CAPABILITY_FORBIDDEN",
                        "plan_key": entitlement_ctx.plan_key,
                        "limit_key": "allow_basic_run",
                        "required_plan": "starter",
                        "upgrade_hint": "Basic run is not available on your current plan.",
                    },
                )

            ensure_dataset_window_limits(
                entitlement_ctx,
                train_start=parse_ddmmyyyy_or_422(payload.train_start_date, "train_start_date"),
                train_end=parse_ddmmyyyy_or_422(payload.train_end_date, "train_end_date"),
                backtest_start=parse_ddmmyyyy_or_422(payload.backtest_start_date, "backtest_start_date"),
                backtest_end=parse_ddmmyyyy_or_422(payload.backtest_end_date, "backtest_end_date"),
            )
            ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled_feature["cards"]))
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_datasets",
                limit_key="max_datasets",
            )
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_feature_sets",
                limit_key="max_feature_sets",
            )

            dataset_name = build_basic_dataset_name(symbol)
            feature_set_name = build_basic_feature_set_name(symbol, _humanize_key(feature_template_key))
            strategy_snapshot_name = build_basic_rule_based_strategy_name(
                symbol,
                _humanize_key(payload.rule_template),
            )

            await conn.execute(
                """
                INSERT INTO saved_datasets (
                    id,
                    user_id,
                    name,
                    provider,
                    market_type,
                    symbol,
                    timeframe,
                    train_start_date,
                    train_end_date,
                    backtest_start_date,
                    backtest_end_date,
                    data_inputs_json,
                    source_groups_json,
                    estimated_train_rows,
                    estimated_backtest_rows,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5,
                    $6,
                    $7,
                    $8,
                    $9,
                    $10,
                    $11,
                    $12::jsonb,
                    $13::jsonb,
                    $14,
                    $15,
                    'ready'
                )
                """,
                dataset_id,
                current_user.id,
                dataset_name,
                BASIC_PROVIDER,
                BASIC_MARKET_TYPE,
                symbol,
                payload.timeframe,
                payload.train_start_date,
                payload.train_end_date,
                payload.backtest_start_date,
                payload.backtest_end_date,
                json.dumps(BASIC_DEFAULT_DATA_SOURCES, ensure_ascii=True),
                json.dumps(BASIC_DEFAULT_SOURCE_GROUPS, ensure_ascii=True),
                _estimate_rows(
                    timeframe=payload.timeframe,
                    start_date=payload.train_start_date,
                    end_date=payload.train_end_date,
                ),
                _estimate_rows(
                    timeframe=payload.timeframe,
                    start_date=payload.backtest_start_date,
                    end_date=payload.backtest_end_date,
                ),
            )

            await conn.execute(
                """
                INSERT INTO saved_feature_sets (
                    id,
                    user_id,
                    name,
                    description,
                    feature_mode,
                    feature_plan_ui_spec,
                    canonical_plan_payload_json,
                    canonical_plan_hash,
                    max_lookback_bars,
                    schema_version,
                    op_catalog_version,
                    feature_columns_json,
                    required_source_groups_json,
                    status
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    $5,
                    $6::jsonb,
                    $7::jsonb,
                    $8,
                    $9,
                    $10,
                    $11,
                    $12::jsonb,
                    $13::jsonb,
                    'ready'
                )
                """,
                feature_set_id,
                current_user.id,
                feature_set_name,
                f"Basic rule-based template {_humanize_key(payload.rule_template)}",
                str(compiled_feature["feature_mode"]),
                json.dumps(feature_plan_ui_spec, ensure_ascii=True),
                json.dumps(dict(compiled_feature["canonical_plan_payload"]), ensure_ascii=True),
                str(compiled_feature["canonical_plan_hash"]),
                int(compiled_feature["max_lookback_bars"]),
                int(compiled_feature["schema_version"]),
                int(compiled_feature["op_catalog_version"]),
                json.dumps(list(compiled_feature["feature_columns"]), ensure_ascii=True),
                json.dumps(required_feature_groups, ensure_ascii=True),
            )

            compiled_strategy = compile_strategy_or_422(
                feature_columns=list(compiled_feature["feature_columns"]),
                direction=str(rule_template["direction"]),
                entry_rules=[dict(item) for item in list(rule_template["entry_rules"])],
                exit_rules=[dict(item) for item in list(rule_template["exit_rules"])],
                max_entry_rules=int(get_required_limit_int(entitlement_ctx, "max_strategy_entry_rules")),
                max_exit_rules=int(get_required_limit_int(entitlement_ctx, "max_strategy_exit_rules")),
                max_conditions_per_rule=int(get_required_limit_int(entitlement_ctx, "max_strategy_conditions_per_rule")),
                max_total_conditions=int(get_required_limit_int(entitlement_ctx, "max_strategy_total_conditions")),
            )

            await ensure_parallel_run_capacity(conn, ctx=entitlement_ctx)
            ensure_monthly_run_allowance(entitlement_ctx, reserve_amount=1)

            execution_policy = _build_execution_policy_from_request(
                decision_payload=payload.decision.model_dump(mode="python"),
                paperbroker_payload=payload.paperbroker.model_dump(mode="python"),
            )
            policy = {
                "modeltrainer": {},
                "decision": dict(execution_policy["decision"]),
                "paperbroker": dict(execution_policy["paperbroker"]),
            }

            dataset_row = {
                "id": dataset_id,
                "name": dataset_name,
                "provider": BASIC_PROVIDER,
                "market_type": BASIC_MARKET_TYPE,
                "symbol": symbol,
                "timeframe": payload.timeframe,
                "train_start_date": payload.train_start_date,
                "train_end_date": payload.train_end_date,
                "backtest_start_date": payload.backtest_start_date,
                "backtest_end_date": payload.backtest_end_date,
                "source_groups_json": list(BASIC_DEFAULT_SOURCE_GROUPS),
            }
            feature_set_row = {
                "id": feature_set_id,
                "name": feature_set_name,
                "feature_mode": str(compiled_feature["feature_mode"]),
                "feature_plan_ui_spec": dict(feature_plan_ui_spec),
                "feature_columns_json": list(compiled_feature["feature_columns"]),
                "required_source_groups_json": list(required_feature_groups),
                "canonical_plan_hash": str(compiled_feature["canonical_plan_hash"]),
                "max_lookback_bars": int(compiled_feature["max_lookback_bars"]),
                "schema_version": int(compiled_feature["schema_version"]),
                "op_catalog_version": int(compiled_feature["op_catalog_version"]),
                "canonical_plan_payload_json": dict(compiled_feature["canonical_plan_payload"]),
            }
            strategy_row = {
                "id": strategy_snapshot_id,
                "name": strategy_snapshot_name,
                "direction": str(compiled_strategy["direction"]),
                "required_features_json": list(compiled_strategy["required_features"]),
                "canonical_strategy_payload_json": dict(compiled_strategy["canonical_strategy_payload"]),
                "canonical_strategy_hash": str(compiled_strategy["canonical_strategy_hash"]),
                "schema_version": int(compiled_strategy["schema_version"]),
                "op_catalog_version": int(compiled_strategy["op_catalog_version"]),
            }

            compiled_run_config = _build_rule_based_compiled_run_config(
                dataset_row=dataset_row,
                feature_set_row=feature_set_row,
                strategy_row=strategy_row,
                policy=policy,
            )
            config_hash = build_compiled_config_hash(compiled_run_config)
            compiled_blob, compiled_encoding = compress_compiled_run_config(compiled_run_config)
            snapshot_config = _build_rule_based_snapshot_config(
                dataset_row=dataset_row,
                feature_set_row=feature_set_row,
                strategy_row=strategy_row,
                config_hash=config_hash,
                policy=policy,
            )
            snapshot_config["plan"] = {
                "plan_key": entitlement_ctx.plan_key,
                "plan_name": entitlement_ctx.plan_name,
                "limits": dict(entitlement_ctx.limits),
                "capabilities": dict(entitlement_ctx.capabilities),
            }
            snapshot_config["notify_on_completion"] = bool(payload.notify_on_completion)
            artifact_retention_days = get_required_limit_int(entitlement_ctx, "artifact_retention_days")

            dispatch_id = str(uuid.uuid4())
            dispatch_message = RunDispatchMessage(
                dispatch_id=dispatch_id,
                run_id=run_id,
                user_id=current_user.id,
                config_hash=config_hash,
                created_at=utc_now_iso(),
            )
            dispatch_payload = dispatch_message.model_dump(mode="python")

            run_name = _resolve_run_name(
                payload_name=payload.run_name,
                dataset_name=dataset_name,
                symbol=symbol,
            )
            notes_value = str(payload.notes or "").strip() or None

            await conn.execute(
                """
                INSERT INTO runs (
                    id,
                    user_id,
                    run_name,
                    notes,
                    run_type,
                    dataset_id,
                    feature_set_id,
                    label_set_id,
                    model_id,
                    strategy_id,
                    dataset_snapshot_id,
                    dataset_snapshot_name,
                    feature_set_snapshot_id,
                    feature_set_snapshot_name,
                    label_set_snapshot_id,
                    label_set_snapshot_name,
                    model_snapshot_id,
                    model_snapshot_name,
                    strategy_snapshot_id,
                    strategy_snapshot_name,
                    notify_on_completion,
                    plan_key_at_creation,
                    entitlement_snapshot_json,
                    limits_snapshot_json,
                    usage_run_reservation_id,
                    usage_optimizer_reservation_id,
                    artifact_retention_days_at_creation,
                    status,
                    current_step,
                    progress_pct,
                    last_event_sequence,
                    display_message,
                    symbol,
                    timeframe
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3,
                    $4,
                    'rule_based',
                    $5::uuid,
                    $6::uuid,
                    NULL,
                    NULL,
                    NULL,
                    $7::uuid,
                    $8,
                    $9::uuid,
                    $10,
                    NULL,
                    NULL,
                    NULL,
                    NULL,
                    $11::uuid,
                    $12,
                    $13,
                    $14,
                    $15::jsonb,
                    $16::jsonb,
                    NULL,
                    NULL,
                    $17,
                    'queued',
                    'queued',
                    0,
                    1,
                    'Queued',
                    $18,
                    $19
                )
                """,
                run_id,
                current_user.id,
                run_name,
                notes_value,
                dataset_id,
                feature_set_id,
                dataset_id,
                dataset_name,
                feature_set_id,
                feature_set_name,
                strategy_snapshot_id,
                strategy_snapshot_name,
                bool(payload.notify_on_completion),
                entitlement_ctx.plan_key,
                json.dumps(
                    {
                        "plan_key": entitlement_ctx.plan_key,
                        "plan_name": entitlement_ctx.plan_name,
                        "capabilities": dict(entitlement_ctx.capabilities),
                    },
                    ensure_ascii=True,
                ),
                json.dumps(dict(entitlement_ctx.limits), ensure_ascii=True),
                int(artifact_retention_days),
                symbol,
                payload.timeframe,
            )

            run_reservation_id = await reserve_usage(
                conn,
                user_id=current_user.id,
                metric_key="runs",
                amount=1,
                run_id=run_id,
                source="run_create_basic_rule_based",
                period_utc=entitlement_ctx.current_period_utc,
                metadata={"plan_key": entitlement_ctx.plan_key},
            )
            await conn.execute(
                """
                UPDATE runs
                SET usage_run_reservation_id = $2::uuid,
                    usage_optimizer_reservation_id = NULL,
                    updated_at = NOW()
                WHERE id = $1::uuid
                """,
                run_id,
                run_reservation_id,
            )

            await conn.execute(
                """
                INSERT INTO run_configs (
                    run_id,
                    config_json,
                    config_hash,
                    canonical_plan_hash,
                    label_spec_hash,
                    compiled_run_config,
                    compiled_encoding,
                    schema_version,
                    op_catalog_version
                )
                VALUES (
                    $1::uuid,
                    $2::jsonb,
                    $3,
                    $4,
                    NULL,
                    $5,
                    $6,
                    $7,
                    $8
                )
                """,
                run_id,
                json.dumps(snapshot_config, ensure_ascii=True),
                config_hash,
                str(compiled_feature["canonical_plan_hash"]),
                compiled_blob,
                compiled_encoding,
                int(compiled_feature["schema_version"]),
                int(compiled_feature["op_catalog_version"]),
            )

            await conn.execute(
                """
                INSERT INTO dispatch_outbox (
                    id,
                    run_id,
                    user_id,
                    dispatch_payload_json,
                    status,
                    publish_attempts
                )
                VALUES (
                    $1::uuid,
                    $2::uuid,
                    $3::uuid,
                    $4::jsonb,
                    'pending',
                    0
                )
                """,
                dispatch_id,
                run_id,
                current_user.id,
                json.dumps(dispatch_payload, ensure_ascii=True),
            )
            await conn.execute(
                """
                INSERT INTO run_events (
                    event_id,
                    event_sequence,
                    run_id,
                    user_id,
                    status,
                    event_type,
                    step,
                    message,
                    progress_pct
                )
                VALUES (
                    $1,
                    $2,
                    $3::uuid,
                    $4::uuid,
                    'queued',
                    'queued',
                    'queued',
                    'Queued',
                    0
                )
                """,
                str(uuid.uuid4()),
                1,
                run_id,
                current_user.id,
            )
            run_response = RunCreateResponse(run_id=run_id, status="queued")
            if normalized_idempotency_key is not None:
                await finalize_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_BASIC_RULE_BASED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                    response_payload=run_response.model_dump(mode="python"),
                    response_status_code=status.HTTP_201_CREATED,
                )
            return run_response


@router.post("", response_model=RunCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_run(
    payload: RunCreateRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket=RUN_IDEMPOTENCY_ENDPOINT_ADVANCED,
        limit_per_minute=RUN_CREATE_RATE_LIMIT_PER_MINUTE,
    )
    normalized_idempotency_key = normalize_idempotency_key(idempotency_key)
    request_hash = ""
    if normalized_idempotency_key:
        request_hash = build_request_hash(payload.model_dump(mode="python"))

    async with pool.acquire() as conn:
        async with conn.transaction():
            if normalized_idempotency_key is not None:
                decision = await check_or_begin_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_ADVANCED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                )
                if decision.action == "replay":
                    return _replay_run_create_response_or_500(decision.response_payload)

            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            if not capability_enabled(entitlement_ctx, "allow_advanced_run", default=False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "CAPABILITY_FORBIDDEN",
                        "plan_key": entitlement_ctx.plan_key,
                        "limit_key": "allow_advanced_run",
                        "required_plan": "starter",
                        "upgrade_hint": "Advanced run is not available on your current plan.",
                    },
                )
            run_response = await _create_run_with_connection(
                conn=conn,
                payload=payload,
                user_id=current_user.id,
                entitlement_ctx=entitlement_ctx,
            )
            if normalized_idempotency_key is not None:
                await finalize_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_ADVANCED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                    response_payload=run_response.model_dump(mode="python"),
                    response_status_code=status.HTTP_201_CREATED,
                )
            return run_response


@router.post("/rule-based", response_model=RunCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_rule_based_run(
    payload: RuleBasedRunCreateRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket=RUN_IDEMPOTENCY_ENDPOINT_RULE_BASED,
        limit_per_minute=RUN_CREATE_RATE_LIMIT_PER_MINUTE,
    )
    normalized_idempotency_key = normalize_idempotency_key(idempotency_key)
    request_hash = ""
    if normalized_idempotency_key:
        request_hash = build_request_hash(payload.model_dump(mode="python"))

    async with pool.acquire() as conn:
        async with conn.transaction():
            if normalized_idempotency_key is not None:
                decision = await check_or_begin_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_RULE_BASED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                )
                if decision.action == "replay":
                    return _replay_run_create_response_or_500(decision.response_payload)

            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            if not capability_enabled(entitlement_ctx, "allow_rule_based_run", default=False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "CAPABILITY_FORBIDDEN",
                        "plan_key": entitlement_ctx.plan_key,
                        "limit_key": "allow_rule_based_run",
                        "required_plan": "starter",
                        "upgrade_hint": "Rule-based run is not available on your current plan.",
                    },
                )
            run_response = await _create_rule_based_run_with_connection(
                conn=conn,
                payload=payload,
                user_id=current_user.id,
                entitlement_ctx=entitlement_ctx,
            )
            if normalized_idempotency_key is not None:
                await finalize_idempotent_request(
                    conn,
                    user_id=current_user.id,
                    endpoint=RUN_IDEMPOTENCY_ENDPOINT_RULE_BASED,
                    idempotency_key=normalized_idempotency_key,
                    request_hash=request_hash,
                    response_payload=run_response.model_dump(mode="python"),
                    response_status_code=status.HTTP_201_CREATED,
                )
            return run_response


@router.get("", response_model=List[RunSummaryResponse])
async def list_runs(
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            r.id,
            r.run_name,
            r.notes,
            r.run_type,
            COALESCE(r.dataset_id::text, r.dataset_snapshot_id::text) AS dataset_id,
            COALESCE(r.feature_set_id::text, r.feature_set_snapshot_id::text) AS feature_set_id,
            COALESCE(r.label_set_id::text, r.label_set_snapshot_id::text) AS label_set_id,
            COALESCE(r.model_id::text, r.model_snapshot_id::text) AS model_id,
            COALESCE(r.strategy_id::text, r.strategy_snapshot_id::text) AS strategy_id,
            r.notify_on_completion,
            r.status,
            r.current_step,
            r.progress_pct,
            r.display_message,
            r.error_message,
            r.symbol,
            r.timeframe,
            r.artifact_root_path,
            r.model_summary_path,
            r.backtest_summary_path,
            r.prediction_summary_path,
            r.decision_summary_path,
            r.broker_summary_path,
            r.equity_curve_path,
            r.wallet_summary_path,
            r.debug_log_path,
            r.requested_at,
            r.started_at,
            r.finished_at,
            COALESCE(d.name, r.dataset_snapshot_name) AS dataset_name,
            d.provider AS dataset_provider,
            d.market_type AS dataset_market_type,
            d.train_start_date AS dataset_train_start_date,
            d.train_end_date AS dataset_train_end_date,
            d.backtest_start_date AS dataset_backtest_start_date,
            d.backtest_end_date AS dataset_backtest_end_date,
            COALESCE(f.name, r.feature_set_snapshot_name) AS feature_set_name,
            COALESCE(l.name, r.label_set_snapshot_name) AS label_set_name,
            COALESCE(m.name, r.model_snapshot_name) AS model_name,
            m.validation_strategy AS model_validation_strategy,
            COALESCE(s.name, r.strategy_snapshot_name) AS strategy_name,
            CASE
                WHEN rc.config_json #>> '{modeltrainer,optimizer_enabled}' IN ('true', 'false')
                THEN (rc.config_json #>> '{modeltrainer,optimizer_enabled}')::boolean
                ELSE NULL
            END AS optimizer_enabled,
            CASE
                WHEN rc.config_json #>> '{modeltrainer,shap_enabled}' IN ('true', 'false')
                THEN (rc.config_json #>> '{modeltrainer,shap_enabled}')::boolean
                ELSE NULL
            END AS shap_enabled
        FROM runs r
        LEFT JOIN run_configs rc ON rc.run_id = r.id
        LEFT JOIN saved_datasets d ON d.id = r.dataset_id
        LEFT JOIN saved_feature_sets f ON f.id = r.feature_set_id
        LEFT JOIN saved_label_sets l ON l.id = r.label_set_id
        LEFT JOIN saved_models m ON m.id = r.model_id
        LEFT JOIN saved_strategies s ON s.id = r.strategy_id
        WHERE r.user_id = $1::uuid
        ORDER BY r.created_at DESC
        LIMIT $2 OFFSET $3
        """,
        current_user.id,
        limit,
        offset,
    )
    return [RunSummaryResponse(**run_row_to_summary(row)) for row in rows]


@router.get("/{run_id}/analytics", response_model=RunAnalyticsResponse)
async def get_run_analytics(
    run_id: str,
    trial_id: Optional[int] = Query(default=None, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)

    run_summary = run_row_to_summary(run_row)
    campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
    requested_trial_id = _normalize_trial_id(trial_id)
    if requested_trial_id is not None and not bool(campaign.get("is_campaign", False)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="trial_id can only be sent for campaign runs",
        )
    selection = _resolve_campaign_trial_selection(
        campaign=campaign,
        requested_trial_id=requested_trial_id,
    )
    if bool(campaign.get("is_campaign", False)) and requested_trial_id is not None and selection.get("active_trial") is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="trial_id was not found in the campaign trial list",
        )

    run_root = _resolve_run_root_path(run_summary)
    active_context = _build_campaign_active_trial_context_payload(
        campaign=campaign,
        selection=selection,
        run_root=run_root,
    )
    active_trial = selection.get("active_trial")
    active_is_selected_trial = bool(selection.get("active_is_selected_model_trial", False))

    if bool(campaign.get("is_campaign", False)) and isinstance(active_trial, dict) and not active_is_selected_trial:
        metrics_payload = _build_campaign_trial_model_summary_payload(
            trial=active_trial,
            run_root=run_root,
        )
        backtest_payload: Dict[str, Any] = {}
        equity_curve: List[Dict[str, Any]] = []
    else:
        results = _load_result_payload(run_summary)
        metrics_payload = dict(results.get("model_summary") or {})
        backtest_payload = dict(results.get("backtest_summary") or {})
        equity_curve = _load_equity_curve_file(str(run_summary.get("equity_curve_path") or ""))

    return RunAnalyticsResponse(
        run_id=run_id,
        metrics=metrics_payload,
        backtest_summary=backtest_payload,
        equity_curve=equity_curve,
        campaign={
            "is_campaign": bool(campaign.get("is_campaign", False)),
            "requested_runs": campaign.get("requested_runs"),
            "attempted_runs": campaign.get("attempted_runs"),
            "successful_runs": campaign.get("successful_runs"),
            "failed_runs": campaign.get("failed_runs"),
            "gate_passed_count": campaign.get("gate_passed_count"),
            "gate_failed_count": campaign.get("gate_failed_count"),
            "selected_model": campaign.get("selected_model"),
            "aggregate_metrics": dict(campaign.get("aggregate_metrics") or {}),
            "selected_trial_id": selection.get("selected_trial_id"),
            "active_trial": active_context,
            "pareto": [
                {
                    "trial_id": _as_optional_int(p.get("trial_id")),
                    "values": [float(v) for v in (p.get("values") or []) if isinstance(v, (int, float))],
                    "model_id": str(p.get("model_id")) if p.get("model_id") is not None else None,
                }
                for p in (campaign.get("pareto") or [])
                if isinstance(p, dict)
            ],
        }
        if bool(campaign.get("is_campaign", False))
        else None,
    )


@router.get("/{run_id}/model-insights", response_model=RunModelInsightsResponse)
async def get_run_model_insights(
    run_id: str,
    trial_id: Optional[int] = Query(default=None, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)
        artifact_rows = await conn.fetch(
            """
            SELECT artifact_key, artifact_path
            FROM run_artifacts
            WHERE run_id = $1::uuid
              AND visibility = 'user_visible'
            ORDER BY id DESC
            """,
            run_id,
        )
    allow_shap_insights = bool(capability_enabled(entitlement_ctx, "allow_shap", default=False))

    run_summary = run_row_to_summary(run_row)
    campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
    requested_trial_id = _normalize_trial_id(trial_id)
    if requested_trial_id is not None and not bool(campaign.get("is_campaign", False)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="trial_id can only be sent for campaign runs",
        )
    selection = _resolve_campaign_trial_selection(campaign=campaign, requested_trial_id=requested_trial_id)
    if bool(campaign.get("is_campaign", False)) and requested_trial_id is not None and selection.get("active_trial") is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="trial_id was not found in the campaign trial list",
        )

    run_root = _resolve_run_root_path(run_summary)
    active_trial = selection.get("active_trial")
    active_is_selected_trial = bool(selection.get("active_is_selected_model_trial", False))
    active_trial_context = _build_campaign_active_trial_context_payload(
        campaign=campaign,
        selection=selection,
        run_root=run_root,
    )

    if bool(campaign.get("is_campaign", False)) and isinstance(active_trial, dict) and not active_is_selected_trial:
        model_summary = _build_campaign_trial_model_summary_payload(
            trial=active_trial,
            run_root=run_root,
        )
        by_key = _build_campaign_trial_model_insights_paths(trial=active_trial, run_root=run_root)
    else:
        results = _load_result_payload(run_summary)
        model_summary = dict(results.get("model_summary") or {})
        by_key = {}
        for row in artifact_rows:
            key = str(row["artifact_key"] or "").strip().lower()
            if not key or key in by_key:
                continue
            by_key[key] = str(row["artifact_path"] or "").strip()

    decision_baseline = dict(model_summary.get("decision_baseline") or {})
    overall_metrics = dict(model_summary.get("overall_metrics") or {})
    validation_strategy = str(run_summary.get("validation_strategy") or "unknown")

    train_report = _load_json_file(by_key.get("train_report", ""))
    shap_report = _load_json_file(by_key.get("shap_report", ""))
    shap_enabled = bool(((train_report.get("shap") or {}).get("enabled")) if isinstance(train_report, dict) else False)

    ret_quantiles = _load_shap_distribution_quantiles(by_key.get("shap_ret_oof", ""), prefix="shap_ret__")
    unc_quantiles = _load_shap_distribution_quantiles(by_key.get("shap_unc_oof", ""), prefix="shap_unc__")

    shap_global = dict((shap_report.get("global_importance") or {})) if isinstance(shap_report, dict) else {}
    shap_reconstruction = dict((shap_report.get("reconstruction") or {})) if isinstance(shap_report, dict) else {}
    shap_rows = dict((shap_report.get("rows") or {})) if isinstance(shap_report, dict) else {}
    ret_recon = dict((shap_reconstruction.get("ret") or {}))
    unc_recon = dict((shap_reconstruction.get("unc") or {}))

    fold_metrics = []
    fold_count = int(model_summary.get("fold_count") or 0)
    if isinstance(train_report, dict):
        fold_metrics_raw = train_report.get("fold_metrics")
        if isinstance(fold_metrics_raw, list):
            fold_metrics = [dict(item) for item in fold_metrics_raw if isinstance(item, dict)]
            if fold_count <= 0:
                fold_count = len(fold_metrics)

    shap_available = bool(shap_report)
    trial_has_model_outputs = bool(active_trial_context.get("has_model_outputs", False))
    if not allow_shap_insights:
        shap_enabled = False
        shap_available = False
        shap_message = "SHAP insights are available on Pro and Enterprise plans."
        ret_quantiles = {}
        unc_quantiles = {}
        shap_global = {}
        ret_recon = {}
        unc_recon = {}
        shap_rows = {}
    elif bool(campaign.get("is_campaign", False)) and not trial_has_model_outputs:
        shap_enabled = False
        shap_available = False
        shap_message = str(active_trial_context.get("message") or "Model artifacts are unavailable for this trial.")
        ret_quantiles = {}
        unc_quantiles = {}
        shap_global = {}
        ret_recon = {}
        unc_recon = {}
        shap_rows = {}
    elif not shap_enabled:
        shap_message = "SHAP was disabled for this run."
    elif shap_available:
        shap_message = "SHAP artifacts are available."
    else:
        shap_message = "SHAP was enabled but report artifacts were not found."

    gate_fail_reasons = [str(item) for item in list(decision_baseline.get("gate_fail_reasons") or [])]
    coverage = {
        "rows_input": model_summary.get("rows_input"),
        "rows_used": model_summary.get("rows_used"),
        "rows_after_date_filter": model_summary.get("rows_after_date_filter"),
        "oof_coverage": overall_metrics.get("oof_coverage"),
    }

    # ICIR: IC consistency across folds (mean/std). Also computed from fold_metrics for older runs.
    fold_ic_values: List[float] = []
    for item in fold_metrics:
        ic_raw = item.get("ic_spearman")
        if ic_raw is None:
            continue
        try:
            ic_val = float(ic_raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(ic_val):
            fold_ic_values.append(ic_val)
    ic_mean: Optional[float] = None
    ic_std: Optional[float] = None
    icir: Optional[float] = None
    if len(fold_ic_values) >= 1:
        ic_mean = float(sum(fold_ic_values) / len(fold_ic_values))
    if len(fold_ic_values) >= 2:
        _mean = ic_mean if ic_mean is not None else 0.0
        _var = sum((v - _mean) ** 2 for v in fold_ic_values) / (len(fold_ic_values) - 1)
        ic_std = float(math.sqrt(_var))
        if ic_std > 1e-12:
            icir = float(_mean / ic_std)

    response_payload = {
        "run_id": run_id,
        "shap": {
            "enabled": bool(shap_enabled),
            "available": bool(shap_available),
            "message": shap_message,
            "ret_top_features": list(shap_global.get("ret_top_mean_abs") or []),
            "unc_top_features": list(shap_global.get("unc_top_mean_abs") or []),
            "reconstruction_ret": {
                "rows": int(ret_recon.get("rows") or 0),
                "mae": ret_recon.get("mae"),
                "p95_abs": ret_recon.get("p95_abs"),
                "max_abs": ret_recon.get("max_abs"),
            },
            "reconstruction_unc": {
                "rows": int(unc_recon.get("rows") or 0),
                "mae": unc_recon.get("mae"),
                "p95_abs": unc_recon.get("p95_abs"),
                "max_abs": unc_recon.get("max_abs"),
            },
            "distribution": {
                "ret_abs_quantiles": ret_quantiles,
                "unc_abs_quantiles": unc_quantiles,
            },
        },
        "validation": {
            "strategy": validation_strategy,
            "fold_count": int(fold_count),
            "fold_metrics": fold_metrics,
            "coverage": coverage,
        },
        "quality_flags": {
            "selection_passed": model_summary.get("selection_passed"),
            "gate_passed": decision_baseline.get("gate_passed"),
            "gate_fail_reasons": gate_fail_reasons,
        },
        "kpis": {
            "fold_count": int(fold_count),
            "oof_coverage_pct": (float(overall_metrics.get("oof_coverage")) * 100.0)
            if overall_metrics.get("oof_coverage") is not None
            else None,
            "rows_used": model_summary.get("rows_used"),
            "shap_ret_rows": shap_rows.get("ret_oof_rows"),
            "shap_unc_rows": shap_rows.get("unc_oof_rows"),
            "shap_reconstruction_mae_ret": ret_recon.get("mae"),
            "ic_mean": ic_mean,
            "ic_std": ic_std,
            "icir": icir,
        },
        "context": {
            "is_campaign": bool(campaign.get("is_campaign", False)),
            "selected_trial_id": selection.get("selected_trial_id"),
            "active_trial": active_trial_context,
        },
    }
    return RunModelInsightsResponse(**response_payload)


@router.get("/{run_id}/campaign-trials", response_model=CampaignTrialsResponse)
async def get_run_campaign_trials(
    run_id: str,
    limit: int = Query(default=25, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    q: str = Query(default=""),
    status_filter: str = Query(default="all"),
    gate_filter: str = Query(default="all"),
    sort: str = Query(default="run_index_desc"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    status_filter_value = str(status_filter or "all").strip().lower()
    gate_filter_value = str(gate_filter or "all").strip().lower()
    sort_value = str(sort or "run_index_desc").strip().lower()

    if status_filter_value not in CAMPAIGN_STATUS_FILTERS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid status_filter")
    if gate_filter_value not in CAMPAIGN_GATE_FILTERS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid gate_filter")
    if sort_value not in CAMPAIGN_SORT_KEYS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid sort")

    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)

    campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
    if not bool(campaign.get("is_campaign", False)):
        return CampaignTrialsResponse(
            run_id=run_id,
            is_campaign=False,
            total=0,
            limit=int(limit),
            offset=int(offset),
            status_filter=status_filter_value,
            gate_filter=gate_filter_value,
            sort=sort_value,
            rows=[],
        )

    rows = list(campaign.get("trials") or [])
    if status_filter_value != "all":
        rows = [row for row in rows if str(row.get("status") or "").lower() == status_filter_value]
    if gate_filter_value == "passed":
        rows = [row for row in rows if bool(row.get("gate_passed", False))]
    if gate_filter_value == "failed":
        rows = [
            row
            for row in rows
            if str(row.get("status") or "").lower() == "success" and not bool(row.get("gate_passed", False))
        ]
    query_value = str(q or "").strip().lower()
    if query_value:
        query_terms = [term for term in query_value.split() if term]
        if query_terms:
            rows = [row for row in rows if _campaign_trial_matches_query(row, query_terms)]

    sorted_rows = _sort_campaign_trials(rows, sort_value)
    total_rows = len(sorted_rows)
    paged_rows = sorted_rows[offset : offset + limit]

    return CampaignTrialsResponse(
        run_id=run_id,
        is_campaign=True,
        total=int(total_rows),
        limit=int(limit),
        offset=int(offset),
        status_filter=status_filter_value,
        gate_filter=gate_filter_value,
        sort=sort_value,
        rows=[CampaignTrialRowResponse(**row) for row in paged_rows],
    )


@router.get("/{run_id}", response_model=RunDetailResponse)
async def get_run_detail(
    run_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

        timeline_rows = await conn.fetch(
            """
            SELECT
                id,
                event_id,
                event_sequence,
                run_id,
                user_id,
                status,
                event_type,
                step,
                message,
                progress_pct,
                error_code,
                error_message,
                created_at
            FROM run_events
            WHERE run_id = $1::uuid
              AND user_id = $2::uuid
            ORDER BY id ASC
            """,
            run_id,
            current_user.id,
        )
        artifact_rows = await conn.fetch(
            """
            SELECT id, run_id, artifact_key, artifact_path, artifact_type, size_bytes, metadata_json, created_at
            FROM run_artifacts
            WHERE run_id = $1::uuid
              AND visibility = 'user_visible'
              AND artifact_type NOT LIKE '%_dir'
            ORDER BY id ASC
            """,
            run_id,
        )
        allowed_artifact_keys = filter_artifact_keys_for_export_tier(
            entitlement_ctx,
            (str(row["artifact_key"]) for row in artifact_rows),
        )

    run_summary = run_row_to_summary(run_row)
    results_payload = _load_result_payload(run_summary)

    return RunDetailResponse(
        run=RunSummaryResponse(**run_summary),
        timeline=[RunEventResponse(**run_event_row_to_response(row)) for row in timeline_rows],
        results=results_payload,
        artifacts=[
            RunArtifactResponse(
                **{
                    **run_artifact_row_to_response(row),
                    "can_download": str(row["artifact_key"] or "").strip().lower() in allowed_artifact_keys,
                }
            )
            for row in artifact_rows
        ],
    )


async def _load_run_row(conn: asyncpg.Connection, run_id: str):
    return await conn.fetchrow(
        """
        SELECT
            r.id,
            r.user_id,
            r.run_name,
            r.notes,
            r.run_type,
            COALESCE(r.dataset_id::text, r.dataset_snapshot_id::text) AS dataset_id,
            COALESCE(r.feature_set_id::text, r.feature_set_snapshot_id::text) AS feature_set_id,
            COALESCE(r.label_set_id::text, r.label_set_snapshot_id::text) AS label_set_id,
            COALESCE(r.model_id::text, r.model_snapshot_id::text) AS model_id,
            COALESCE(r.strategy_id::text, r.strategy_snapshot_id::text) AS strategy_id,
            r.notify_on_completion,
            r.status,
            r.current_step,
            r.progress_pct,
            r.display_message,
            r.error_message,
            r.symbol,
            r.timeframe,
            r.artifact_root_path,
            r.model_summary_path,
            r.backtest_summary_path,
            r.prediction_summary_path,
            r.decision_summary_path,
            r.broker_summary_path,
            r.equity_curve_path,
            r.wallet_summary_path,
            r.debug_log_path,
            r.requested_at,
            r.started_at,
            r.finished_at,
            COALESCE(d.name, r.dataset_snapshot_name) AS dataset_name,
            d.provider AS dataset_provider,
            d.market_type AS dataset_market_type,
            d.train_start_date AS dataset_train_start_date,
            d.train_end_date AS dataset_train_end_date,
            d.backtest_start_date AS dataset_backtest_start_date,
            d.backtest_end_date AS dataset_backtest_end_date,
            COALESCE(f.name, r.feature_set_snapshot_name) AS feature_set_name,
            COALESCE(l.name, r.label_set_snapshot_name) AS label_set_name,
            COALESCE(m.name, r.model_snapshot_name) AS model_name,
            COALESCE(s.name, r.strategy_snapshot_name) AS strategy_name,
            COALESCE(
                rc.config_json #>> '{modeltrainer,validation_strategy}',
                m.validation_strategy
            ) AS model_validation_strategy,
            CASE
                WHEN rc.config_json #>> '{modeltrainer,optimizer_enabled}' IN ('true', 'false')
                THEN (rc.config_json #>> '{modeltrainer,optimizer_enabled}')::boolean
                ELSE NULL
            END AS optimizer_enabled,
            CASE
                WHEN rc.config_json #>> '{modeltrainer,shap_enabled}' IN ('true', 'false')
                THEN (rc.config_json #>> '{modeltrainer,shap_enabled}')::boolean
                ELSE NULL
            END AS shap_enabled
        FROM runs r
        LEFT JOIN run_configs rc ON rc.run_id = r.id
        LEFT JOIN saved_datasets d ON d.id = r.dataset_id
        LEFT JOIN saved_feature_sets f ON f.id = r.feature_set_id
        LEFT JOIN saved_label_sets l ON l.id = r.label_set_id
        LEFT JOIN saved_models m ON m.id = r.model_id
        LEFT JOIN saved_strategies s ON s.id = r.strategy_id
        WHERE r.id = $1::uuid
        """,
        run_id,
    )


def _is_path_within_root(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _load_json_file(path_value: str) -> Dict[str, Any]:
    raw = str(path_value or "").strip()
    if not raw:
        return {}
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return {}
    if isinstance(payload, dict):
        return payload
    return {}


def _load_json_list_file(path_value: str) -> List[Dict[str, Any]]:
    raw = str(path_value or "").strip()
    if not raw:
        return []
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    rows = payload.get("models")
    if not isinstance(rows, list):
        return []
    normalized = []
    for row in rows:
        if isinstance(row, dict):
            normalized.append(dict(row))
    return normalized


def _load_jsonl_rows(path_value: str) -> List[Dict[str, Any]]:
    raw = str(path_value or "").strip()
    if not raw:
        return []
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return []

    rows: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                row_raw = line.strip()
                if not row_raw:
                    continue
                try:
                    payload = json.loads(row_raw)
                except Exception:
                    continue
                if isinstance(payload, dict):
                    rows.append(dict(payload))
    except Exception:
        return []
    return rows


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def _as_optional_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except Exception:
        return None


def _as_optional_float(value: Any) -> Optional[float]:
    try:
        return float(value)
    except Exception:
        return None


def _safe_campaign_trial_failure_reason(raw_error: Any) -> str:
    raw = str(raw_error or "").replace("\n", " ").replace("\r", " ").strip()
    lowered = raw.lower()
    if not lowered:
        return "Trial execution failed."
    if (
        ("feature ablation" in lowered and "active feature" in lowered)
    ):
        return "No active features remained after feature ablation."
    if ("dataset" in lowered and "path" in lowered) and (
        "not found" in lowered
        or "missing" in lowered
    ):
        return "Required dataset artifact was unavailable for this trial."
    if "out of memory" in lowered or "memoryerror" in lowered or "oom" in lowered:
        return "Trial stopped due to resource limits."
    if (
        "timeout" in lowered
        or "timed out" in lowered
    ):
        return "Trial timed out."
    return "Trial execution failed due to validation/runtime constraints."


def _normalize_campaign_trial_row(row: Dict[str, Any]) -> Dict[str, Any]:
    gate_fail_reasons_raw = row.get("gate_fail_reasons")
    gate_fail_reasons = gate_fail_reasons_raw if isinstance(gate_fail_reasons_raw, list) else []
    active_feature_count_by_tf_raw = row.get("active_feature_count_by_tf")
    active_feature_count_by_tf = active_feature_count_by_tf_raw if isinstance(active_feature_count_by_tf_raw, dict) else {}
    included_subgroups_raw = row.get("included_subgroups")
    included_subgroups = included_subgroups_raw if isinstance(included_subgroups_raw, list) else []
    excluded_subgroups_raw = row.get("excluded_subgroups")
    excluded_subgroups = excluded_subgroups_raw if isinstance(excluded_subgroups_raw, list) else []
    overall_metrics_raw = row.get("overall_metrics")
    overall_metrics = overall_metrics_raw if isinstance(overall_metrics_raw, dict) else {}
    selection_fail_reasons_raw = row.get("selection_fail_reasons")
    selection_fail_reasons = selection_fail_reasons_raw if isinstance(selection_fail_reasons_raw, list) else []
    status = str(row.get("status") or "failed").strip().lower() or "failed"
    raw_failure_reason = str(row.get("failure_reason") or "").strip()
    failure_reason = None
    if status == "failed":
        failure_reason = raw_failure_reason or _safe_campaign_trial_failure_reason(row.get("error"))

    return {
        "run_index": _as_int(row.get("run_index"), 0),
        "trial_id": _as_optional_int(row.get("trial_id")),
        "status": status,
        "gate_passed": None if row.get("gate_passed") is None else bool(row.get("gate_passed")),
        "gate_fail_reasons": [str(item) for item in gate_fail_reasons],
        "rank": _as_optional_int(row.get("rank")),
        "rank_score": _as_optional_float(row.get("rank_score")),
        "model_id": str(row.get("model_id")) if row.get("model_id") is not None else None,
        "artifact_dir": str(row.get("artifact_dir")) if row.get("artifact_dir") is not None else None,
        "baseline_mean_net_bps_all": _as_optional_float(row.get("baseline_mean_net_bps_all")),
        "baseline_worst_fold_mean_net_bps_all": _as_optional_float(
            row.get("baseline_worst_fold_mean_net_bps_all")
        ),
        "baseline_top1_mean_net_bps_all": _as_optional_float(row.get("baseline_top1_mean_net_bps_all")),
        "baseline_p1_5_mean_net_bps_all": _as_optional_float(row.get("baseline_p1_5_mean_net_bps_all")),
        "baseline_trade_count": _as_optional_int(row.get("baseline_trade_count")),
        "baseline_trade_rate": _as_optional_float(row.get("baseline_trade_rate")),
        "baseline_hit_rate": _as_optional_float(row.get("baseline_hit_rate")),
        "baseline_mean_net_bps_trade": _as_optional_float(row.get("baseline_mean_net_bps_trade")),
        "active_feature_count": _as_optional_int(row.get("active_feature_count")),
        "active_feature_count_by_tf": {str(k): v for k, v in active_feature_count_by_tf.items()},
        "included_subgroups": [str(item) for item in included_subgroups],
        "excluded_subgroups": [str(item) for item in excluded_subgroups],
        "started_utc": str(row.get("started_utc")) if row.get("started_utc") is not None else None,
        "finished_utc": str(row.get("finished_utc")) if row.get("finished_utc") is not None else None,
        "duration_sec": _as_optional_float(row.get("duration_sec")),
        "error": failure_reason,
        "failure_reason": failure_reason,
        "overall_metrics": {str(k): v for k, v in overall_metrics.items()},
        "selection_status": row.get("selection_status"),
        "selection_passed": None if row.get("selection_passed") is None else bool(row.get("selection_passed")),
        "selection_fail_reasons": [str(item) for item in selection_fail_reasons],
        "rows_input": _as_optional_int(row.get("rows_input")),
        "rows_used": _as_optional_int(row.get("rows_used")),
        "rows_after_date_filter": _as_optional_int(row.get("rows_after_date_filter")),
    }


def _sort_campaign_trials(rows: List[Dict[str, Any]], sort: str) -> List[Dict[str, Any]]:
    normalized_sort = str(sort or "run_index_desc").strip().lower()
    if normalized_sort not in CAMPAIGN_SORT_KEYS:
        normalized_sort = "run_index_desc"

    if normalized_sort == "run_index_asc":
        return sorted(rows, key=lambda row: _as_int(row.get("run_index"), 0))
    if normalized_sort == "run_index_desc":
        return sorted(rows, key=lambda row: _as_int(row.get("run_index"), 0), reverse=True)
    if normalized_sort == "rank_score_asc":
        return sorted(rows, key=lambda row: _as_optional_float(row.get("rank_score")) or float("-inf"))
    if normalized_sort == "rank_score_desc":
        return sorted(rows, key=lambda row: _as_optional_float(row.get("rank_score")) or float("-inf"), reverse=True)
    if normalized_sort == "mean_net_asc":
        return sorted(
            rows,
            key=lambda row: _as_optional_float(row.get("baseline_mean_net_bps_all")) or float("-inf"),
        )
    if normalized_sort == "mean_net_desc":
        return sorted(
            rows,
            key=lambda row: _as_optional_float(row.get("baseline_mean_net_bps_all")) or float("-inf"),
            reverse=True,
        )
    if normalized_sort == "trade_count_asc":
        return sorted(rows, key=lambda row: _as_optional_int(row.get("baseline_trade_count")) or -1)
    if normalized_sort == "trade_count_desc":
        return sorted(rows, key=lambda row: _as_optional_int(row.get("baseline_trade_count")) or -1, reverse=True)
    return sorted(rows, key=lambda row: _as_int(row.get("run_index"), 0), reverse=True)


def _campaign_trial_matches_query(row: Dict[str, Any], query_terms: List[str]) -> bool:
    gate_label = "-"
    gate_value = row.get("gate_passed")
    if gate_value is True:
        gate_label = "passed"
    elif gate_value is False:
        gate_label = "failed"
    status = str(row.get("status") or "").strip().lower()
    safe_failure_reason = ""
    if status == "failed":
        safe_failure_reason = (
            str(row.get("failure_reason") or "").strip()
            or _safe_campaign_trial_failure_reason(row.get("error"))
        )
    haystack_parts: List[str] = [
        str(row.get("run_index") or ""),
        str(row.get("trial_id") or ""),
        str(row.get("status") or ""),
        str(row.get("model_id") or ""),
        str(row.get("rank") or ""),
        safe_failure_reason,
        gate_label,
    ]
    gate_fail_reasons = row.get("gate_fail_reasons")
    if isinstance(gate_fail_reasons, list):
        haystack_parts.extend(str(item) for item in gate_fail_reasons)
    haystack = " ".join(haystack_parts).lower()
    return all(term in haystack for term in query_terms)


async def _load_campaign_artifact_paths(
    conn: asyncpg.Connection,
    run_id: str,
) -> Dict[str, str]:
    rows = await conn.fetch(
        """
        SELECT artifact_key, artifact_path
        FROM run_artifacts
        WHERE run_id = $1::uuid
          AND visibility = 'user_visible'
          AND artifact_key = ANY($2::text[])
        ORDER BY id DESC
        """,
        run_id,
        list(CAMPAIGN_ARTIFACT_KEYS),
    )
    by_key: Dict[str, str] = {}
    for row in rows:
        key = str(row["artifact_key"] or "").strip()
        path = str(row["artifact_path"] or "").strip()
        if not key or not path or key in by_key:
            continue
        by_key[key] = path
    return by_key


def _load_campaign_payload(
    *,
    artifact_paths: Dict[str, str],
) -> Dict[str, Any]:
    runs_rows = _load_jsonl_rows(str(artifact_paths.get("optimizer_runs") or ""))
    best_model_rows = _load_json_list_file(str(artifact_paths.get("optimizer_best_models") or ""))
    summary = _load_json_file(str(artifact_paths.get("optimizer_summary") or ""))
    pareto = _load_json_list_file(str(artifact_paths.get("optimizer_pareto") or ""))

    is_campaign = bool(artifact_paths) or bool(runs_rows) or bool(best_model_rows) or bool(summary) or bool(pareto)
    if not is_campaign:
        return {
            "is_campaign": False,
            "trials": [],
            "summary": {},
            "best_models": [],
            "pareto": [],
        }

    trials = [_normalize_campaign_trial_row(row) for row in runs_rows]
    by_model_id_rank: Dict[str, int] = {}
    by_model_id_score: Dict[str, float] = {}
    for row in best_model_rows:
        model_id = str(row.get("model_id") or "").strip()
        if not model_id:
            continue
        by_model_id_rank[model_id] = _as_int(row.get("rank"), 0)
        by_model_id_score[model_id] = _as_optional_float(row.get("rank_score")) or 0.0

    for row in trials:
        model_id = str(row.get("model_id") or "").strip()
        if not model_id:
            continue
        if row.get("rank") is None and model_id in by_model_id_rank:
            row["rank"] = by_model_id_rank[model_id]
        if row.get("rank_score") is None and model_id in by_model_id_score:
            row["rank_score"] = by_model_id_score[model_id]

    selected_model: Optional[Dict[str, Any]] = None
    selected_from_summary = summary.get("selected_model")
    if isinstance(selected_from_summary, dict):
        selected_model = _normalize_campaign_trial_row(selected_from_summary)
    elif best_model_rows:
        selected_model = _normalize_campaign_trial_row(best_model_rows[0])
    else:
        successful_sorted = [row for row in _sort_campaign_trials(trials, "rank_score_desc") if row.get("status") == "success"]
        if successful_sorted:
            selected_model = dict(successful_sorted[0])

    successful_runs = _as_int(summary.get("successful_runs"), -1)
    failed_runs = _as_int(summary.get("failed_runs"), -1)
    if successful_runs < 0:
        successful_runs = sum(1 for row in trials if str(row.get("status")) == "success")
    if failed_runs < 0:
        failed_runs = sum(1 for row in trials if str(row.get("status")) == "failed")

    gate_passed_count = _as_int(summary.get("gate_passed_count"), -1)
    gate_failed_count = _as_int(summary.get("gate_failed_count"), -1)
    if gate_passed_count < 0:
        gate_passed_count = sum(
            1 for row in trials if str(row.get("status")) == "success" and bool(row.get("gate_passed", False))
        )
    if gate_failed_count < 0:
        gate_failed_count = sum(
            1 for row in trials if str(row.get("status")) == "success" and not bool(row.get("gate_passed", False))
        )

    attempted_runs = _as_int(summary.get("attempted_runs"), -1)
    if attempted_runs < 0:
        attempted_runs = _as_int(summary.get("total_runs"), -1)
    if attempted_runs < 0:
        attempted_runs = len(trials)

    requested_runs = _as_optional_int(summary.get("requested_runs"))
    aggregate_metrics = {
        "best_model_count": _as_int(summary.get("best_model_count"), len(best_model_rows)),
        "pareto_model_count": int(len(pareto)),
        "successful_rate_pct": 0.0
        if attempted_runs <= 0
        else round((float(successful_runs) / float(attempted_runs)) * 100.0, 2),
        # --- Optuna transparency (P1.2): objective names, importance, convergence ---
        "objective_names": list(summary.get("objective_names") or []),
        "param_importance": dict(summary.get("param_importance") or {}),
        "optimization_history": list(summary.get("optimization_history") or []),
    }

    return {
        "is_campaign": True,
        "requested_runs": requested_runs,
        "attempted_runs": int(attempted_runs),
        "successful_runs": int(successful_runs),
        "failed_runs": int(failed_runs),
        "gate_passed_count": int(gate_passed_count),
        "gate_failed_count": int(gate_failed_count),
        "selected_model": selected_model,
        "aggregate_metrics": aggregate_metrics,
        "trials": trials,
        "summary": summary,
        "best_models": best_model_rows,
        "pareto": pareto,
    }


def _resolve_run_root_path(run_summary: Dict[str, Any]) -> Optional[Path]:
    raw = str(run_summary.get("artifact_root_path") or "").strip()
    if not raw:
        return None
    try:
        return Path(raw).expanduser().resolve()
    except Exception:
        return None


def _resolve_path_within_run_root(path_value: str, run_root: Optional[Path]) -> Optional[Path]:
    raw = str(path_value or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw).expanduser().resolve()
    except Exception:
        return None
    if run_root is not None and not _is_path_within_root(path, run_root):
        return None
    return path


def _normalize_trial_id(value: Any) -> Optional[int]:
    trial_id = _as_optional_int(value)
    if trial_id is None or trial_id < 0:
        return None
    return int(trial_id)


def _build_campaign_trial_lookup(campaign: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    by_id: Dict[int, Dict[str, Any]] = {}
    for row in list(campaign.get("trials") or []):
        if not isinstance(row, dict):
            continue
        trial_id = _normalize_trial_id(row.get("trial_id"))
        if trial_id is None or trial_id in by_id:
            continue
        by_id[trial_id] = dict(row)
    return by_id


def _resolve_campaign_trial_selection(
    *,
    campaign: Dict[str, Any],
    requested_trial_id: Optional[int],
) -> Dict[str, Any]:
    is_campaign = bool(campaign.get("is_campaign", False))
    if not is_campaign:
        return {
            "selected_trial": None,
            "selected_trial_id": None,
            "active_trial": None,
            "active_trial_id": None,
            "active_is_selected_model_trial": False,
        }

    trial_by_id = _build_campaign_trial_lookup(campaign)
    selected_trial_raw = campaign.get("selected_model")
    selected_trial = dict(selected_trial_raw) if isinstance(selected_trial_raw, dict) else None
    selected_trial_id = _normalize_trial_id(selected_trial.get("trial_id")) if selected_trial else None
    if selected_trial is not None and selected_trial_id is not None and selected_trial_id not in trial_by_id:
        trial_by_id[selected_trial_id] = dict(selected_trial)

    active_trial_id = _normalize_trial_id(requested_trial_id) if requested_trial_id is not None else selected_trial_id
    active_trial = trial_by_id.get(active_trial_id) if active_trial_id is not None else None

    if active_trial is None and requested_trial_id is None:
        fallback_trials = _sort_campaign_trials(list(trial_by_id.values()), "rank_score_desc")
        for row in fallback_trials:
            if str(row.get("status") or "").lower() == "success":
                active_trial = dict(row)
                active_trial_id = _normalize_trial_id(active_trial.get("trial_id"))
                break

    if active_trial is None and requested_trial_id is None and selected_trial is not None:
        active_trial = dict(selected_trial)
        active_trial_id = selected_trial_id

    active_is_selected = (
        active_trial_id is not None
        and selected_trial_id is not None
        and int(active_trial_id) == int(selected_trial_id)
    )
    return {
        "selected_trial": selected_trial,
        "selected_trial_id": selected_trial_id,
        "active_trial": active_trial,
        "active_trial_id": active_trial_id,
        "active_is_selected_model_trial": bool(active_is_selected),
    }


def _campaign_trial_artifact_dir(
    *,
    trial: Dict[str, Any],
    run_root: Optional[Path],
) -> Optional[Path]:
    artifact_dir = _resolve_path_within_run_root(str(trial.get("artifact_dir") or ""), run_root)
    if artifact_dir is None or not artifact_dir.exists() or not artifact_dir.is_dir():
        return None
    return artifact_dir


def _campaign_trial_model_file(
    *,
    trial: Dict[str, Any],
    run_root: Optional[Path],
    key: str,
) -> Optional[Path]:
    filename = CAMPAIGN_TRIAL_MODEL_FILES.get(str(key))
    if not filename:
        return None
    artifact_dir = _campaign_trial_artifact_dir(trial=trial, run_root=run_root)
    if artifact_dir is None:
        return None
    path = (artifact_dir / filename).resolve()
    if run_root is not None and not _is_path_within_root(path, run_root):
        return None
    if not path.exists() or not path.is_file():
        return None
    return path


def _campaign_trial_has_model_outputs(
    *,
    trial: Dict[str, Any],
    run_root: Optional[Path],
) -> bool:
    return _campaign_trial_model_file(trial=trial, run_root=run_root, key="oof_predictions") is not None


def _build_campaign_active_trial_context_payload(
    *,
    campaign: Dict[str, Any],
    selection: Dict[str, Any],
    run_root: Optional[Path],
) -> Dict[str, Any]:
    if not bool(campaign.get("is_campaign", False)):
        return {
            "trial_id": None,
            "status": "unavailable",
            "gate_passed": None,
            "has_model_outputs": False,
            "has_full_outputs": False,
            "is_selected_model_trial": False,
            "message": "",
        }

    active_trial = selection.get("active_trial")
    active_trial_id = _normalize_trial_id(selection.get("active_trial_id"))
    is_selected_model_trial = bool(selection.get("active_is_selected_model_trial", False))

    if not isinstance(active_trial, dict):
        return {
            "trial_id": active_trial_id,
            "status": "unavailable",
            "gate_passed": None,
            "has_model_outputs": False,
            "has_full_outputs": False,
            "is_selected_model_trial": False,
            "message": "Selected trial could not be resolved from campaign outputs.",
        }

    has_model_outputs = _campaign_trial_has_model_outputs(trial=active_trial, run_root=run_root)
    has_full_outputs = bool(is_selected_model_trial)
    if has_full_outputs:
        message = "Full run outputs are available for this trial."
    elif has_model_outputs:
        message = "Only model-level outputs are available for this trial. Backtest, broker, and equity are selected-model only."
    else:
        message = "This trial did not produce model artifacts."

    return {
        "trial_id": active_trial_id,
        "status": str(active_trial.get("status") or "unknown"),
        "gate_passed": None if active_trial.get("gate_passed") is None else bool(active_trial.get("gate_passed")),
        "has_model_outputs": bool(has_model_outputs),
        "has_full_outputs": bool(has_full_outputs),
        "is_selected_model_trial": bool(is_selected_model_trial),
        "message": message,
    }


def _build_campaign_trial_model_summary_payload(
    *,
    trial: Dict[str, Any],
    run_root: Optional[Path],
) -> Dict[str, Any]:
    overall_metrics_raw = trial.get("overall_metrics")
    overall_metrics = dict(overall_metrics_raw) if isinstance(overall_metrics_raw, dict) else {}
    train_report_path = _campaign_trial_model_file(trial=trial, run_root=run_root, key="train_report")
    train_report = _load_json_file(str(train_report_path)) if train_report_path is not None else {}

    report_overall_raw = train_report.get("overall_metrics")
    if isinstance(report_overall_raw, dict):
        overall_metrics = dict(report_overall_raw)

    fold_metrics_raw = train_report.get("fold_metrics")
    fold_metrics = [dict(item) for item in fold_metrics_raw if isinstance(item, dict)] if isinstance(fold_metrics_raw, list) else []

    selection_fail_reasons_raw = trial.get("selection_fail_reasons")
    selection_fail_reasons = (
        [str(item) for item in selection_fail_reasons_raw]
        if isinstance(selection_fail_reasons_raw, list)
        else []
    )

    decision_baseline = {
        "thresholds": {},
        "trade_count": _as_int(trial.get("baseline_trade_count"), 0),
        "trade_rate": _as_optional_float(trial.get("baseline_trade_rate")) or 0.0,
        "mean_net_bps_all": _as_optional_float(trial.get("baseline_mean_net_bps_all")) or 0.0,
        "mean_net_bps_trade": _as_optional_float(trial.get("baseline_mean_net_bps_trade")) or 0.0,
        "hit_rate": _as_optional_float(trial.get("baseline_hit_rate")) or 0.0,
        "top1_mean_net_bps_all": _as_optional_float(trial.get("baseline_top1_mean_net_bps_all")) or 0.0,
        "p1_5_mean_net_bps_all": _as_optional_float(trial.get("baseline_p1_5_mean_net_bps_all")) or 0.0,
        "worst_fold_mean_net_bps_all": _as_optional_float(trial.get("baseline_worst_fold_mean_net_bps_all")),
        "gate_passed": None if trial.get("gate_passed") is None else bool(trial.get("gate_passed")),
        "gate_fail_reasons": [str(item) for item in list(trial.get("gate_fail_reasons") or [])],
    }

    return {
        "decision_baseline": decision_baseline,
        "overall_metrics": overall_metrics,
        "selection_status": trial.get("selection_status"),
        "selection_passed": trial.get("selection_passed"),
        "selection_fail_reasons": selection_fail_reasons,
        "fold_count": int(len(fold_metrics)),
        "fold_metrics": fold_metrics,
        "rows_input": train_report.get("rows_input"),
        "rows_used": train_report.get("rows_used"),
        "rows_after_date_filter": train_report.get("rows_after_date_filter"),
    }


def _build_campaign_trial_model_insights_paths(
    *,
    trial: Dict[str, Any],
    run_root: Optional[Path],
) -> Dict[str, str]:
    by_key: Dict[str, str] = {}
    for key in ("train_report", "shap_report", "shap_ret_oof", "shap_unc_oof"):
        path = _campaign_trial_model_file(trial=trial, run_root=run_root, key=key)
        if path is None:
            continue
        by_key[key] = str(path)
    return by_key


def _load_equity_curve_file(path_value: str) -> List[Dict[str, Any]]:
    raw = str(path_value or "").strip()
    if not raw:
        return []
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return []

    points = payload.get("points") if isinstance(payload, dict) else payload
    if not isinstance(points, list):
        return []

    normalized: List[Dict[str, Any]] = []
    for item in points:
        if not isinstance(item, dict):
            continue
        timestamp = str(item.get("timestamp") or "").strip()
        if not timestamp:
            continue
        try:
            equity_pct = float(item.get("equity_pct") or 0.0)
            benchmark_raw = item.get("benchmark_pct")
            drawdown_raw = item.get("drawdown_pct")
            normalized.append(
                {
                    "timestamp": timestamp,
                    "equity_pct": equity_pct,
                    "benchmark_pct": None if benchmark_raw is None else float(benchmark_raw),
                    "drawdown_pct": None if drawdown_raw is None else float(drawdown_raw),
                }
            )
        except Exception:
            continue
    return normalized


def _load_result_payload(run_summary: Dict[str, Any]) -> Dict[str, Any]:
    results: Dict[str, Any] = {}
    path_by_key = {
        "model_summary": run_summary.get("model_summary_path"),
        "backtest_summary": run_summary.get("backtest_summary_path"),
        "prediction_summary": run_summary.get("prediction_summary_path"),
        "decision_summary": run_summary.get("decision_summary_path"),
        "broker_summary": run_summary.get("broker_summary_path"),
    }
    for key, path_value in path_by_key.items():
        payload = _load_json_file(str(path_value or ""))
        if payload:
            results[key] = payload
    return results


def _load_shap_distribution_quantiles(path_value: str, *, prefix: str) -> Dict[str, Any]:
    raw = str(path_value or "").strip()
    if not raw:
        return {}
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return {}
    try:
        df = pd.read_parquet(path)
    except Exception:
        return {}
    shap_cols = [str(col) for col in df.columns if str(col).startswith(prefix)]
    if not shap_cols:
        return {}
    try:
        values = df[shap_cols].to_numpy(dtype="float64")
        abs_vals = pd.Series(np.abs(values).ravel())
        abs_vals = abs_vals[pd.notna(abs_vals)]
        if abs_vals.empty:
            return {}
        return {
            "q50": float(abs_vals.quantile(0.50)),
            "q75": float(abs_vals.quantile(0.75)),
            "q90": float(abs_vals.quantile(0.90)),
            "q95": float(abs_vals.quantile(0.95)),
            "q99": float(abs_vals.quantile(0.99)),
        }
    except Exception:
        return {}


async def _refresh_run_trade_rows_from_artifact(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    user_id: str,
) -> int:
    run_row = await conn.fetchrow(
        """
        SELECT artifact_root_path
        FROM runs
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        run_id,
        user_id,
    )
    if run_row is None:
        return 0
    run_root_raw = str(run_row["artifact_root_path"] or "").strip()
    run_root = Path(run_root_raw).resolve() if run_root_raw else None
    if run_root is None:
        return 0

    artifact_row = await conn.fetchrow(
        """
        SELECT artifact_path
        FROM run_artifacts
        WHERE run_id = $1::uuid
          AND artifact_key = 'paperbroker_trades_closed'
        ORDER BY id DESC
        LIMIT 1
        """,
        run_id,
    )
    if artifact_row is None:
        return 0

    artifact_path_raw = str(artifact_row["artifact_path"] or "").strip()
    if not artifact_path_raw:
        return 0
    artifact_path = Path(artifact_path_raw).resolve()
    if not artifact_path.exists() or not artifact_path.is_file():
        return 0
    if not _is_path_within_root(artifact_path, run_root):
        return 0

    df = _load_preview_df(artifact_path)
    # Canonical ingest (ms timestamps + explainability columns) lives in repositories;
    # push (terminal event) and pull (this path) use the same function.
    return await replace_run_trade_rows_from_df(conn, run_id=run_id, user_id=user_id, df=df)


async def _ensure_trade_rows_fresh(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    user_id: str,
) -> None:
    """Re-ingests from parquet if trade rows are missing OR contain timestamps that
    collapsed to 1970 because of an old/faulty ingest (self-heal).

    The old push ingest did not use unit='ms', so times ended up in 1970; those runs were
    not refreshed by the pull path either because their table was not empty. The threshold
    check here (entry_ts before 2001) detects the broken rows and triggers the fixed ingest.
    """
    needs_refresh = bool(
        await conn.fetchval(
            """
            SELECT
                COUNT(*) = 0
                OR COUNT(*) FILTER (
                    WHERE entry_ts < '2001-01-01T00:00:00Z'::timestamptz
                ) > 0
            FROM run_trade_rows
            WHERE run_id = $1::uuid
            """,
            run_id,
        )
    )
    if needs_refresh:
        await _refresh_run_trade_rows_from_artifact(conn, run_id=run_id, user_id=user_id)


@router.post("/{run_id}/events/session", response_model=RunEventStreamSessionResponse)
async def create_run_events_session(
    run_id: str,
    request: Request,
    response: Response,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
    settings=Depends(get_settings),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.events.session",
        limit_per_minute=RUN_STREAM_SESSION_RATE_LIMIT_PER_MINUTE,
    )
    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)

    issued = issue_stream_token(
        secret=settings.stream_token_secret,
        user_id=current_user.id,
        run_id=run_id,
        ttl_seconds=settings.stream_token_ttl_seconds,
    )

    response.set_cookie(
        key=settings.stream_cookie_name,
        value=issued["token"],
        httponly=True,
        secure=settings.stream_cookie_secure,
        samesite=settings.stream_cookie_samesite,
        max_age=settings.stream_token_ttl_seconds,
        path=f"/api/v1/runs/{run_id}/events/stream",
    )
    return RunEventStreamSessionResponse(run_id=run_id, expires_at=issued["expires_at"])


@router.get("/{run_id}/events/stream")
async def stream_run_events(
    run_id: str,
    request: Request,
    last_event_id: int = Query(default=0, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Settings are not ready")
    claims = _read_stream_claims_from_cookie(request=request, settings=settings)
    claim_user_id = str(claims["user_id"])
    claim_run_id = str(claims["run_id"])
    if claim_run_id != run_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Event stream cookie does not match run_id",
        )

    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, claim_user_id)

    async def _event_generator():
        cursor = int(last_event_id)
        while True:
            if await request.is_disconnected():
                break

            rows = await pool.fetch(
                """
                SELECT
                    id,
                    event_id,
                    event_sequence,
                    run_id,
                    user_id,
                    status,
                    event_type,
                    step,
                    message,
                    progress_pct,
                    error_code,
                    error_message,
                    created_at
                FROM run_events
                WHERE run_id = $1::uuid
                  AND user_id = $2::uuid
                  AND id > $3
                ORDER BY id ASC
                LIMIT 200
                """,
                run_id,
                claim_user_id,
                cursor,
            )
            if rows:
                for row in rows:
                    payload = run_event_row_to_response(row)
                    cursor = max(cursor, int(payload["id"]))
                    body = json.dumps(payload, ensure_ascii=True)
                    yield f"id: {payload['id']}\n"
                    yield "event: run_event\n"
                    yield f"data: {body}\n\n"
                continue

            yield "event: ping\n"
            yield "data: {}\n\n"
            await asyncio.sleep(STREAM_POLL_INTERVAL_SECONDS)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{run_id}/artifacts/preview")
async def preview_run_artifact(
    run_id: str,
    request: Request,
    artifact_key: str = Query(..., min_length=1, max_length=128),
    trial_id: Optional[int] = Query(default=None, ge=0),
    limit: int = Query(default=200, ge=1, le=2000),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.artifacts.preview",
        limit_per_minute=RUN_ARTIFACT_ACCESS_RATE_LIMIT_PER_MINUTE,
    )
    if str(artifact_key).strip().lower() == "debug_log":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    requested_trial_id = _normalize_trial_id(trial_id)
    artifact_key_value = str(artifact_key).strip()
    artifact_key_lower = artifact_key_value.lower()

    artifact_id_value: int = 0
    artifact_type_value = "parquet"
    filename_value = ""
    path: Optional[Path] = None

    async with pool.acquire() as conn:
        # A preview (in-app, first N rows) is NOT an export/download; it only shows the user
        # the result of their own run on screen. Therefore the export_tier gate
        # (ensure_artifact_export_allowed) is NOT applied here; it still protects the real
        # download/CSV export endpoints. Access is limited by ownership + rate limiting.
        # NOTE: when the permission system is reworked, the preview policy should be
        # deliberately re-evaluated (the missing gate is intentional, not an oversight).
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        run_summary = run_row_to_summary(run_row)
        run_root = _resolve_run_root_path(run_summary)
        if run_root is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Artifact not found",
            )

        campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)
        campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
        if requested_trial_id is not None and not bool(campaign.get("is_campaign", False)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="trial_id can only be sent for campaign runs",
            )

        selection = _resolve_campaign_trial_selection(campaign=campaign, requested_trial_id=requested_trial_id)
        if bool(campaign.get("is_campaign", False)) and requested_trial_id is not None and selection.get("active_trial") is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="trial_id was not found in the campaign trial list",
            )

        active_trial = selection.get("active_trial")
        if artifact_key_lower == "oof_predictions" and isinstance(active_trial, dict):
            trial_path = _campaign_trial_model_file(
                trial=active_trial,
                run_root=run_root,
                key="oof_predictions",
            )
            if trial_path is not None:
                path = trial_path
                artifact_id_value = 0
                artifact_type_value = "parquet"
                filename_value = trial_path.name
            elif requested_trial_id is not None:
                return {
                    "artifact_id": 0,
                    "artifact_key": artifact_key_value,
                    "artifact_type": "parquet",
                    "filename": "oof_predictions.parquet",
                    "columns": [],
                    "row_count": 0,
                    "rows": [],
                }

        if path is None:
            artifact_row = await conn.fetchrow(
                """
                SELECT id, artifact_key, artifact_path, artifact_type, metadata_json
                FROM run_artifacts
                WHERE run_id = $1::uuid
                  AND artifact_key = $2
                  AND visibility = 'user_visible'
                ORDER BY id DESC
                LIMIT 1
                """,
                run_id,
                artifact_key,
            )
            if artifact_row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

            artifact_path = str(artifact_row["artifact_path"] or "").strip()
            if not artifact_path:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact path is empty")

            path = Path(artifact_path).resolve()
            if not path.exists() or not path.is_file():
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file not found")
            if not _is_path_within_root(path, run_root):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Artifact not found",
                )
            metadata = parse_json_dict_lenient(artifact_row["metadata_json"])
            artifact_id_value = int(artifact_row["id"])
            artifact_type_value = str(artifact_row["artifact_type"])
            filename_value = str(metadata.get("filename") or "").strip() or path.name

    df = _load_preview_df(path)
    # oof_predictions: the first rows are the walk-forward warmup/embargo zone (fold_id=-1) and
    # have NO out-of-fold prediction (pred_ret_bps_oof = NaN). Skip them in the preview so the
    # signals tab shows the model's real predictions instead of empty/zero warmup rows.
    if artifact_key_lower == "oof_predictions" and "pred_ret_bps_oof" in df.columns:
        predicted = df[df["pred_ret_bps_oof"].notna()]
        if not predicted.empty:
            df = predicted
    head = df.head(int(limit))
    rows = [
        {str(col): _normalize_json_value(row[col]) for col in head.columns}
        for row in head.to_dict(orient="records")
    ]
    return {
        "artifact_id": artifact_id_value,
        "artifact_key": artifact_key_value,
        "artifact_type": artifact_type_value,
        "filename": filename_value or path.name,
        "columns": [str(col) for col in head.columns],
        "row_count": int(len(rows)),
        "rows": rows,
    }


@router.get("/{run_id}/trades", response_model=RunTradesListResponse)
async def list_run_trades(
    run_id: str,
    request: Request,
    trial_id: Optional[int] = Query(default=None, ge=0),
    q: str = Query(default="", max_length=120),
    side: str = Query(default="all", pattern="^(all|long|short)$"),
    entry_from: Optional[str] = Query(default=None),
    entry_to: Optional[str] = Query(default=None),
    limit: int = Query(default=8, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.trades.list",
        limit_per_minute=RUN_ARTIFACT_ACCESS_RATE_LIMIT_PER_MINUTE,
    )
    requested_trial_id = _normalize_trial_id(trial_id)
    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        # Trade table explainability (reason codes + cost breakdown) is now available on all
        # plans (including free). SHAP model insights stay separate (allow_shap); these fields
        # contain no SHAP data, only the reason/cost columns of the trade table.
        allow_trade_explainability = True
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        if requested_trial_id is not None:
            campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)
            campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
            if not bool(campaign.get("is_campaign", False)):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id can only be sent for campaign runs",
                )
            selection = _resolve_campaign_trial_selection(campaign=campaign, requested_trial_id=requested_trial_id)
            if selection.get("active_trial") is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id was not found in the campaign trial list",
                )
            if not bool(selection.get("active_is_selected_model_trial", False)):
                return RunTradesListResponse(
                    rows=[],
                    total=0,
                    limit=int(limit),
                    offset=int(offset),
                    showing_from=0,
                    showing_to=0,
                )

        await _ensure_trade_rows_fresh(conn, run_id=run_id, user_id=current_user.id)

        where_parts = ["run_id = $1::uuid", "user_id = $2::uuid"]
        params: List[Any] = [run_id, current_user.id]

        query_text = str(q or "").strip()
        if query_text:
            params.append(f"%{query_text.lower()}%")
            where_parts.append(f"LOWER(trade_id) LIKE ${len(params)}")

        side_value = str(side or "all").strip().lower()
        if side_value in {"long", "short"}:
            params.append(side_value)
            where_parts.append(f"side = ${len(params)}")

        if entry_from:
            ts_from = pd.to_datetime(entry_from, utc=True, errors="coerce")
            if pd.isna(ts_from):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid entry_from")
            params.append(ts_from.isoformat())
            where_parts.append(f"entry_ts >= ${len(params)}::timestamptz")

        if entry_to:
            ts_to = pd.to_datetime(entry_to, utc=True, errors="coerce")
            if pd.isna(ts_to):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid entry_to")
            params.append(ts_to.isoformat())
            where_parts.append(f"entry_ts <= ${len(params)}::timestamptz")

        where_sql = " AND ".join(where_parts)
        total = int(
            await conn.fetchval(
                f"SELECT COUNT(*) FROM run_trade_rows WHERE {where_sql}",
                *params,
            )
            or 0
        )

        params.append(int(limit))
        params.append(int(offset))
        rows = await conn.fetch(
            f"""
            SELECT
                trade_id,
                entry_ts,
                exit_ts,
                side,
                entry_price,
                exit_price,
                gross_bps,
                fee_bps,
                net_bps,
                hold_bars,
                status,
                entry_reason_code,
                close_reason_code,
                spread_bps,
                slippage_bps,
                est_cost_bps
            FROM run_trade_rows
            WHERE {where_sql}
            ORDER BY entry_ts DESC, id DESC
            LIMIT ${len(params)-1}
            OFFSET ${len(params)}
            """,
            *params,
        )

    def _explain(value: Any) -> Any:
        # Trade table explainability is available on all plans (allow_trade_explainability).
        return value if allow_trade_explainability else None

    payload_rows = [
        RunTradeRowResponse(
            trade_id=str(row["trade_id"]),
            entry_ts=str(row["entry_ts"].isoformat() if row["entry_ts"] is not None else ""),
            exit_ts=str(row["exit_ts"].isoformat() if row["exit_ts"] is not None else ""),
            side=str(row["side"]),
            entry_price=float(row["entry_price"]),
            exit_price=float(row["exit_price"]),
            gross_bps=float(row["gross_bps"]),
            fee_bps=float(row["fee_bps"]),
            net_bps=float(row["net_bps"]),
            hold_bars=int(row["hold_bars"]),
            status=str(row["status"]),
            entry_reason_code=_explain(row["entry_reason_code"]),
            close_reason_code=_explain(row["close_reason_code"]),
            spread_bps=_explain(
                float(row["spread_bps"]) if row["spread_bps"] is not None else None
            ),
            slippage_bps=_explain(
                float(row["slippage_bps"]) if row["slippage_bps"] is not None else None
            ),
            est_cost_bps=_explain(
                float(row["est_cost_bps"]) if row["est_cost_bps"] is not None else None
            ),
        )
        for row in rows
    ]
    showing_from = 0 if total == 0 else int(offset) + 1
    showing_to = min(total, int(offset) + len(payload_rows))
    return RunTradesListResponse(
        rows=payload_rows,
        total=total,
        limit=int(limit),
        offset=int(offset),
        showing_from=showing_from,
        showing_to=showing_to,
    )


async def _load_price_series_points(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    user_id: str,
    max_points: int = 500,
) -> List[RunPriceSeriesPointResponse]:
    run_row = await conn.fetchrow(
        "SELECT artifact_root_path FROM runs WHERE id = $1::uuid AND user_id = $2::uuid",
        run_id,
        user_id,
    )
    if run_row is None:
        return []
    run_root_raw = str(run_row["artifact_root_path"] or "").strip()
    run_root = Path(run_root_raw).resolve() if run_root_raw else None
    if run_root is None:
        return []

    artifact_row = await conn.fetchrow(
        """
        SELECT artifact_path
        FROM run_artifacts
        WHERE run_id = $1::uuid
          AND artifact_key = 'paperbroker_price_series'
        ORDER BY id DESC
        LIMIT 1
        """,
        run_id,
    )
    if artifact_row is None:
        return []
    artifact_path_raw = str(artifact_row["artifact_path"] or "").strip()
    if not artifact_path_raw:
        return []
    artifact_path = Path(artifact_path_raw).resolve()
    if not artifact_path.exists() or not artifact_path.is_file():
        return []
    if not _is_path_within_root(artifact_path, run_root):
        return []

    df = _load_preview_df(artifact_path)
    if df.empty or "timestamp" not in df.columns or "close" not in df.columns:
        return []
    df = df[["timestamp", "close"]].dropna()
    if df.empty:
        return []
    df = df.sort_values("timestamp")
    total_rows = len(df)
    if total_rows > max_points:
        step = max(1, total_rows // max_points)
        df = df.iloc[::step]

    points: List[RunPriceSeriesPointResponse] = []
    for ts_value, close_value in zip(df["timestamp"].tolist(), df["close"].tolist()):
        try:
            points.append(
                RunPriceSeriesPointResponse(timestamp_ms=int(ts_value), close=float(close_value))
            )
        except Exception:
            continue
    return points


@router.get("/{run_id}/price-series", response_model=RunPriceSeriesResponse)
async def get_run_price_series(
    run_id: str,
    request: Request,
    trial_id: Optional[int] = Query(default=None, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.price_series",
        limit_per_minute=RUN_ARTIFACT_ACCESS_RATE_LIMIT_PER_MINUTE,
    )
    requested_trial_id = _normalize_trial_id(trial_id)
    async with pool.acquire() as conn:
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        if requested_trial_id is not None:
            campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)
            campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
            if not bool(campaign.get("is_campaign", False)):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id can only be sent for campaign runs",
                )
            selection = _resolve_campaign_trial_selection(campaign=campaign, requested_trial_id=requested_trial_id)
            if selection.get("active_trial") is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id was not found in the campaign trial list",
                )
            if not bool(selection.get("active_is_selected_model_trial", False)):
                return RunPriceSeriesResponse(run_id=run_id, points=[], trades=[])

        await _ensure_trade_rows_fresh(conn, run_id=run_id, user_id=current_user.id)

        points = await _load_price_series_points(conn, run_id=run_id, user_id=current_user.id)

        trade_rows = await conn.fetch(
            """
            SELECT trade_id, entry_ts, exit_ts, side, entry_price, exit_price, net_bps, status
            FROM run_trade_rows
            WHERE run_id = $1::uuid AND user_id = $2::uuid
            ORDER BY entry_ts ASC, id ASC
            """,
            run_id,
            current_user.id,
        )

    trades = [
        RunPriceSeriesTradeResponse(
            trade_id=str(row["trade_id"]),
            entry_ts_ms=int(row["entry_ts"].timestamp() * 1000) if row["entry_ts"] is not None else 0,
            exit_ts_ms=int(row["exit_ts"].timestamp() * 1000) if row["exit_ts"] is not None else 0,
            side=str(row["side"]),
            entry_price=float(row["entry_price"]),
            exit_price=float(row["exit_price"]),
            net_bps=float(row["net_bps"]),
            status=str(row["status"]),
        )
        for row in trade_rows
    ]
    return RunPriceSeriesResponse(run_id=run_id, points=points, trades=trades)


@router.get("/{run_id}/trades/export.csv")
async def export_run_trades_csv(
    run_id: str,
    request: Request,
    trial_id: Optional[int] = Query(default=None, ge=0),
    q: str = Query(default="", max_length=120),
    side: str = Query(default="all", pattern="^(all|long|short)$"),
    entry_from: Optional[str] = Query(default=None),
    entry_to: Optional[str] = Query(default=None),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.trades.export_csv",
        limit_per_minute=RUN_TRADES_EXPORT_RATE_LIMIT_PER_MINUTE,
    )
    requested_trial_id = _normalize_trial_id(trial_id)
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        ensure_trades_csv_export_allowed(entitlement_ctx)
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_row = await _load_run_row(conn, run_id)
        if run_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
        if requested_trial_id is not None:
            campaign_artifact_paths = await _load_campaign_artifact_paths(conn, run_id)
            campaign = _load_campaign_payload(artifact_paths=campaign_artifact_paths)
            if not bool(campaign.get("is_campaign", False)):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id can only be sent for campaign runs",
                )
            selection = _resolve_campaign_trial_selection(campaign=campaign, requested_trial_id=requested_trial_id)
            if selection.get("active_trial") is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="trial_id was not found in the campaign trial list",
                )
            if not bool(selection.get("active_is_selected_model_trial", False)):
                buffer = io.StringIO()
                writer = csv.writer(buffer)
                writer.writerow(
                    [
                        "trade_id",
                        "entry_ts",
                        "exit_ts",
                        "side",
                        "entry_price",
                        "exit_price",
                        "gross_bps",
                        "fee_bps",
                        "net_bps",
                        "hold_bars",
                        "status",
                    ]
                )
                filename = f"run-{run_id}-trades.csv"
                return Response(
                    content=buffer.getvalue(),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename=\"{filename}\"'},
                )

        await _ensure_trade_rows_fresh(conn, run_id=run_id, user_id=current_user.id)

        where_parts = ["run_id = $1::uuid", "user_id = $2::uuid"]
        params: List[Any] = [run_id, current_user.id]

        query_text = str(q or "").strip()
        if query_text:
            params.append(f"%{query_text.lower()}%")
            where_parts.append(f"LOWER(trade_id) LIKE ${len(params)}")

        side_value = str(side or "all").strip().lower()
        if side_value in {"long", "short"}:
            params.append(side_value)
            where_parts.append(f"side = ${len(params)}")

        if entry_from:
            ts_from = pd.to_datetime(entry_from, utc=True, errors="coerce")
            if pd.isna(ts_from):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid entry_from")
            params.append(ts_from.isoformat())
            where_parts.append(f"entry_ts >= ${len(params)}::timestamptz")

        if entry_to:
            ts_to = pd.to_datetime(entry_to, utc=True, errors="coerce")
            if pd.isna(ts_to):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid entry_to")
            params.append(ts_to.isoformat())
            where_parts.append(f"entry_ts <= ${len(params)}::timestamptz")

        where_sql = " AND ".join(where_parts)
        rows = await conn.fetch(
            f"""
            SELECT
                trade_id,
                entry_ts,
                exit_ts,
                side,
                entry_price,
                exit_price,
                gross_bps,
                fee_bps,
                net_bps,
                hold_bars,
                status
            FROM run_trade_rows
            WHERE {where_sql}
            ORDER BY entry_ts DESC, id DESC
            """,
            *params,
        )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "trade_id",
            "entry_ts",
            "exit_ts",
            "side",
            "entry_price",
            "exit_price",
            "gross_bps",
            "fee_bps",
            "net_bps",
            "hold_bars",
            "status",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                str(row["trade_id"]),
                row["entry_ts"].isoformat() if row["entry_ts"] is not None else "",
                row["exit_ts"].isoformat() if row["exit_ts"] is not None else "",
                str(row["side"]),
                float(row["entry_price"]),
                float(row["exit_price"]),
                float(row["gross_bps"]),
                float(row["fee_bps"]),
                float(row["net_bps"]),
                int(row["hold_bars"]),
                str(row["status"]),
            ]
        )
    content = buffer.getvalue()
    filename = f"run-{run_id}-trades.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{run_id}/artifacts/download")
async def download_run_artifact(
    run_id: str,
    request: Request,
    artifact_key: str = Query(..., min_length=1, max_length=128),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.artifacts.download_single",
        limit_per_minute=RUN_ARTIFACT_ACCESS_RATE_LIMIT_PER_MINUTE,
    )
    if str(artifact_key).strip().lower() == "debug_log":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        ensure_artifact_export_allowed(entitlement_ctx, artifact_key=artifact_key)
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_root_row = await conn.fetchrow(
            """
            SELECT artifact_root_path
            FROM runs
            WHERE id = $1::uuid
            """,
            run_id,
        )
        run_artifact_root = str(run_root_row["artifact_root_path"] or "").strip() if run_root_row is not None else ""

        artifact_row = await conn.fetchrow(
            """
            SELECT artifact_path, metadata_json
            FROM run_artifacts
            WHERE run_id = $1::uuid
              AND artifact_key = $2
              AND visibility = 'user_visible'
            ORDER BY id DESC
            LIMIT 1
            """,
            run_id,
            artifact_key,
        )
        if artifact_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    artifact_path = str(artifact_row["artifact_path"] or "").strip()
    if not artifact_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact path is empty")

    path = Path(artifact_path).resolve()
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file not found")

    run_root = Path(run_artifact_root).resolve() if run_artifact_root else None
    if run_root is None or not _is_path_within_root(path, run_root):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )

    metadata = parse_json_dict_lenient(artifact_row["metadata_json"])
    filename = str(metadata.get("filename") or "").strip() or path.name
    return FileResponse(path=str(path), filename=filename, media_type="application/octet-stream")


@router.get("/{run_id}/artifacts/download-all")
async def download_all_run_artifacts(
    run_id: str,
    request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        bucket="runs.artifacts.download_all",
        limit_per_minute=RUN_TRADES_EXPORT_RATE_LIMIT_PER_MINUTE,
    )
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
        run_root_row = await conn.fetchrow(
            """
            SELECT artifact_root_path
            FROM runs
            WHERE id = $1::uuid
            """,
            run_id,
        )
        run_artifact_root = str(run_root_row["artifact_root_path"] or "").strip() if run_root_row is not None else ""
        if not run_artifact_root:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run artifact root not found")
        run_root = Path(run_artifact_root).resolve()

        artifact_rows = await conn.fetch(
            """
            SELECT id, artifact_key, artifact_path, artifact_type, metadata_json
            FROM run_artifacts
            WHERE run_id = $1::uuid
              AND visibility = 'user_visible'
            ORDER BY id DESC
            """,
            run_id,
        )

        allowed_keys = filter_artifact_keys_for_export_tier(
            entitlement_ctx,
            [str(row["artifact_key"] or "") for row in artifact_rows],
        )

    zip_buffer = io.BytesIO()
    written = 0
    used_names: set[str] = set()

    def _unique_name(name: str) -> str:
        candidate = name
        idx = 1
        while candidate in used_names:
            stem = Path(name).stem
            suffix = Path(name).suffix
            candidate = f"{stem}_{idx}{suffix}"
            idx += 1
        used_names.add(candidate)
        return candidate

    with zipfile.ZipFile(zip_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for row in artifact_rows:
            artifact_key = str(row["artifact_key"] or "").strip()
            if artifact_key.lower() not in allowed_keys:
                continue
            artifact_path_raw = str(row["artifact_path"] or "").strip()
            if not artifact_path_raw:
                continue
            artifact_path = Path(artifact_path_raw).resolve()
            if not artifact_path.exists():
                continue
            if not _is_path_within_root(artifact_path, run_root):
                continue
            metadata = parse_json_dict_lenient(row["metadata_json"])
            if artifact_path.is_file():
                preferred_name = str(metadata.get("filename") or "").strip() or artifact_path.name
                entry_name = _unique_name(preferred_name)
                archive.write(artifact_path, arcname=entry_name)
                written += 1
                continue
            if artifact_path.is_dir():
                for file_path in artifact_path.rglob("*"):
                    if not file_path.is_file():
                        continue
                    if not _is_path_within_root(file_path.resolve(), run_root):
                        continue
                    relative = file_path.resolve().relative_to(run_root)
                    entry_name = _unique_name(str(relative).replace("\\", "/"))
                    archive.write(file_path, arcname=entry_name)
                    written += 1

    if written == 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No downloadable artifacts found, or your plan does not support these artifact types",
        )

    zip_buffer.seek(0)
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="artifacts_{run_id}.zip"'},
    )


@router.post("/{run_id}/cancel", response_model=RunCreateResponse)
async def cancel_run(
    run_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        async with conn.transaction():
            await ensure_run_exists_and_owned_or_404_403(conn, run_id, current_user.id)
            run_row = await conn.fetchrow(
                """
                SELECT
                    id,
                    user_id,
                    status,
                    usage_run_reservation_id,
                    usage_optimizer_reservation_id
                FROM runs
                WHERE id = $1::uuid
                FOR UPDATE
                """,
                run_id,
            )
            if run_row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

            run_status = str(run_row["status"])
            if run_status in TERMINAL_STATES:
                return RunCreateResponse(run_id=run_id, status=run_status)
            if run_status not in {"created", "queued"}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only created/queued runs can be canceled at this stage",
                )

            await conn.execute(
                """
                UPDATE runs
                SET status = 'canceled',
                    current_step = 'canceled',
                    display_message = 'Run canceled',
                    finished_at = COALESCE(finished_at, NOW()),
                    last_event_sequence = last_event_sequence + 1,
                    updated_at = NOW()
                WHERE id = $1::uuid
                """,
                run_id,
            )
            event_seq_row = await conn.fetchrow(
                "SELECT last_event_sequence, progress_pct FROM runs WHERE id = $1::uuid",
                run_id,
            )
            await conn.execute(
                """
                INSERT INTO run_events (
                    event_id,
                    event_sequence,
                    run_id,
                    user_id,
                    status,
                    event_type,
                    step,
                    message,
                    progress_pct
                )
                VALUES (
                    $1,
                    $2,
                    $3::uuid,
                    $4::uuid,
                    'canceled',
                    'canceled',
                    'canceled',
                    'Run canceled',
                    $5
                )
                """,
                str(uuid.uuid4()),
                int(event_seq_row["last_event_sequence"] if event_seq_row is not None else 1),
                run_id,
                current_user.id,
                int(event_seq_row["progress_pct"] if event_seq_row is not None and event_seq_row["progress_pct"] is not None else 0),
            )
            await finalize_run_usage_from_terminal_event(
                conn,
                run_row=run_row,
                status_value="canceled",
                error_code=None,
                artifacts=[],
            )

    return RunCreateResponse(run_id=run_id, status="canceled")
