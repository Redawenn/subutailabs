import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import asyncpg
import pandas as pd

from services.shared_contracts.run_contracts import RunEventMessage
from .utils.json_utils import parse_json_dict_lenient


def command_rowcount(command_tag: str) -> int:
    try:
        return int(command_tag.strip().split(" ")[-1])
    except Exception:
        return 0


def row_to_iso_str(value) -> Optional[str]:
    if value is None:
        return None
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _record_value(row: asyncpg.Record, key: str):
    try:
        return row[key]
    except Exception:
        return None


def _as_optional_bool(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "t", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "f", "no", "n", "off"}:
        return False
    return None


def _parse_event_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("event timestamp must not be empty")
    normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def run_row_to_summary(row: asyncpg.Record) -> Dict[str, Any]:
    label_set_id = _record_value(row, "label_set_id")
    model_id = _record_value(row, "model_id")
    strategy_id = _record_value(row, "strategy_id")
    return {
        "run_id": str(row["id"]),
        "run_name": str(row["run_name"]),
        "notes": _record_value(row, "notes"),
        "run_type": str(_record_value(row, "run_type") or "model"),
        "dataset_id": str(row["dataset_id"]),
        "feature_set_id": str(row["feature_set_id"]),
        "label_set_id": str(label_set_id) if label_set_id is not None else None,
        "model_id": str(model_id) if model_id is not None else None,
        "strategy_id": str(strategy_id) if strategy_id is not None else None,
        "dataset_name": _record_value(row, "dataset_name"),
        "provider": _record_value(row, "dataset_provider"),
        "market_type": _record_value(row, "dataset_market_type"),
        "train_start_date": _record_value(row, "dataset_train_start_date"),
        "train_end_date": _record_value(row, "dataset_train_end_date"),
        "backtest_start_date": _record_value(row, "dataset_backtest_start_date"),
        "backtest_end_date": _record_value(row, "dataset_backtest_end_date"),
        "feature_set_name": _record_value(row, "feature_set_name"),
        "label_set_name": _record_value(row, "label_set_name"),
        "model_name": _record_value(row, "model_name"),
        "validation_strategy": _record_value(row, "model_validation_strategy"),
        "strategy_name": _record_value(row, "strategy_name"),
        "notify_on_completion": bool(_record_value(row, "notify_on_completion")),
        "status": str(row["status"]),
        "current_step": _record_value(row, "current_step"),
        "progress_pct": _record_value(row, "progress_pct"),
        "display_message": _record_value(row, "display_message"),
        "error_message": _record_value(row, "error_message"),
        "symbol": str(row["symbol"]),
        "timeframe": str(row["timeframe"]),
        "artifact_root_path": _record_value(row, "artifact_root_path"),
        "model_summary_path": _record_value(row, "model_summary_path"),
        "backtest_summary_path": _record_value(row, "backtest_summary_path"),
        "prediction_summary_path": _record_value(row, "prediction_summary_path"),
        "decision_summary_path": _record_value(row, "decision_summary_path"),
        "broker_summary_path": _record_value(row, "broker_summary_path"),
        "equity_curve_path": _record_value(row, "equity_curve_path"),
        "wallet_summary_path": _record_value(row, "wallet_summary_path"),
        "debug_log_path": _record_value(row, "debug_log_path"),
        "requested_at": row_to_iso_str(row["requested_at"]),
        "started_at": row_to_iso_str(row["started_at"]),
        "finished_at": row_to_iso_str(row["finished_at"]),
        "optimizer_enabled": _as_optional_bool(_record_value(row, "optimizer_enabled")),
        "shap_enabled": _as_optional_bool(_record_value(row, "shap_enabled")),
    }


def run_event_row_to_response(row: asyncpg.Record) -> Dict[str, Any]:
    payload = {
        "id": int(row["id"]),
        "event_id": str(row["event_id"]),
        "event_sequence": int(row["event_sequence"]),
        "run_id": str(row["run_id"]),
        "user_id": str(row["user_id"]),
        "status": str(row["status"]),
        "event_type": str(row["event_type"]),
        "step": str(row["step"]),
        "message": str(row["message"]),
        "progress_pct": _record_value(row, "progress_pct"),
        "error_code": _record_value(row, "error_code"),
        "error_message": _record_value(row, "error_message"),
        "created_at": row_to_iso_str(row["created_at"]),
    }
    return payload


def run_artifact_row_to_response(row: asyncpg.Record) -> Dict[str, Any]:
    artifact_path = str(row["artifact_path"])
    metadata = parse_json_dict_lenient(row["metadata_json"])
    filename = str(metadata.get("filename") or "").strip() or Path(artifact_path).name
    return {
        "artifact_key": str(row["artifact_key"]),
        "artifact_type": str(row["artifact_type"]),
        "size_bytes": row["size_bytes"],
        "filename": filename,
        "created_at": row_to_iso_str(row["created_at"]),
    }


async def insert_worker_event(conn: asyncpg.Connection, event: RunEventMessage) -> bool:
    created_at = _parse_event_timestamp(event.timestamp)
    command_tag = await conn.execute(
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
            progress_pct,
            error_code,
            error_message,
            created_at
        )
        VALUES (
            $1,
            $2,
            $3::uuid,
            $4::uuid,
            $5,
            $6,
            $7,
            $8,
            $9,
            $10,
            $11,
            $12::timestamptz
        )
        ON CONFLICT (event_id) DO NOTHING
        """,
        event.event_id,
        int(event.event_sequence),
        event.run_id,
        event.user_id,
        event.status,
        event.type,
        event.step,
        event.message,
        event.progress_pct,
        event.error_code,
        event.error_message,
        created_at,
    )
    return command_rowcount(command_tag) > 0


def artifact_visibility_for_key(artifact_key: str, artifact_type: str) -> str:
    key = str(artifact_key or "").strip().lower()
    artifact_type_norm = str(artifact_type or "").strip().lower()
    if key == "debug_log":
        return "admin_only"
    if artifact_type_norm == "run_dir" or artifact_type_norm.endswith("_dir"):
        return "admin_only"
    return "user_visible"


async def upsert_worker_artifacts(conn: asyncpg.Connection, run_id: str, artifacts: Sequence[Dict[str, Any]]):
    for artifact in artifacts:
        artifact_key = str(artifact.get("artifact_key") or "")
        artifact_path = str(artifact.get("artifact_path") or "")
        metadata = dict(artifact.get("metadata") or {})
        if "filename" not in metadata:
            metadata["filename"] = Path(artifact_path).name
        await conn.execute(
            """
            INSERT INTO run_artifacts (
                run_id,
                artifact_key,
                artifact_path,
                artifact_type,
                visibility,
                size_bytes,
                metadata_json
            )
            VALUES ($1::uuid, $2, $3, $4, $5, $6, $7::jsonb)
            ON CONFLICT (run_id, artifact_key, artifact_path)
            DO UPDATE SET
                artifact_type = EXCLUDED.artifact_type,
                visibility = EXCLUDED.visibility,
                size_bytes = EXCLUDED.size_bytes,
                metadata_json = EXCLUDED.metadata_json
            """,
            run_id,
            artifact_key,
            artifact_path,
            str(artifact.get("artifact_type") or "unknown"),
            artifact_visibility_for_key(artifact_key, str(artifact.get("artifact_type") or "unknown")),
            artifact.get("size_bytes"),
            json.dumps(metadata, ensure_ascii=True),
        )


TRADE_ROW_REQUIRED_COLUMNS = {
    "trade_id",
    "entry_ts",
    "exit_ts",
    "position_side",
    "entry_fill_price",
    "exit_fill_price",
    "gross_return_bps",
    "decision_fee_bps_at_entry",
    "realized_net_bps",
    "holding_bars",
}


def _trade_ts_to_dt_utc(value: Any) -> Optional[datetime]:
    # trades_closed.parquet entry_ts/exit_ts are in MILLISECONDS (int). unit="ms" is
    # required; otherwise pandas treats the ints as nanoseconds -> times collapse to 1970
    # (the price series is in ms while trades land in 1970 -> the chart x axis breaks).
    ts = pd.to_datetime(value, unit="ms", utc=True, errors="coerce")
    if pd.isna(ts):
        return None
    return ts.to_pydatetime()


def _trade_status_from_net(net_bps: float) -> str:
    if net_bps > 0.0:
        return "win"
    if net_bps < 0.0:
        return "loss"
    return "flat"


def _trade_optional_float(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


async def replace_run_trade_rows_from_df(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    user_id: str,
    df: Optional[pd.DataFrame],
) -> int:
    """Rebuilds run_trade_rows from the trades_closed parquet DataFrame.

    CANONICAL ingest path: both the terminal event (push, event_consumer) and the lazy query
    (pull, runs route) call THIS. Because it is the single source, the timestamp unit (ms) and
    the column set (including explainability) cannot diverge between the two paths.
    """
    if df is None or df.empty:
        await conn.execute("DELETE FROM run_trade_rows WHERE run_id = $1::uuid", run_id)
        return 0
    if not TRADE_ROW_REQUIRED_COLUMNS.issubset({str(col) for col in df.columns}):
        return 0

    rows_to_insert: List[tuple] = []
    for row in df.to_dict(orient="records"):
        trade_id = str(row.get("trade_id") or "").strip()
        side = str(row.get("position_side") or "").strip().lower()
        if not trade_id or side not in {"long", "short"}:
            continue
        entry_dt = _trade_ts_to_dt_utc(row.get("entry_ts"))
        exit_dt = _trade_ts_to_dt_utc(row.get("exit_ts"))
        if entry_dt is None or exit_dt is None:
            continue
        net_bps = float(row.get("realized_net_bps") or 0.0)
        rows_to_insert.append(
            (
                run_id,
                user_id,
                trade_id,
                entry_dt,
                exit_dt,
                side,
                float(row.get("entry_fill_price") or 0.0),
                float(row.get("exit_fill_price") or 0.0),
                float(row.get("gross_return_bps") or 0.0),
                float(row.get("decision_fee_bps_at_entry") or 0.0),
                net_bps,
                int(row.get("holding_bars") or 0),
                _trade_status_from_net(net_bps),
                str(row.get("entry_reason_code") or "").strip() or None,
                str(row.get("close_reason_code") or "").strip() or None,
                _trade_optional_float(row.get("spread_bps")),
                _trade_optional_float(row.get("slippage_bps")),
                _trade_optional_float(row.get("est_cost_bps_at_entry")),
            )
        )

    await conn.execute("DELETE FROM run_trade_rows WHERE run_id = $1::uuid", run_id)
    if not rows_to_insert:
        return 0

    await conn.executemany(
        """
        INSERT INTO run_trade_rows (
            run_id,
            user_id,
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
        )
        VALUES (
            $1::uuid, $2::uuid, $3, $4::timestamptz, $5::timestamptz, $6,
            $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18
        )
        """,
        rows_to_insert,
    )
    return len(rows_to_insert)


def decode_json_column(raw: Any) -> Dict[str, Any]:
    return parse_json_dict_lenient(raw)
