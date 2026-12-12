from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import asyncpg

from services.shared_contracts.run_contracts import ArtifactRef

from .entitlements import current_utc_period


def _metric_columns(metric_key: str) -> Dict[str, str]:
    key = str(metric_key or "").strip().lower()
    if key == "runs":
        return {
            "reserved": "runs_reserved",
            "consumed": "runs_consumed",
            "released": "runs_released",
            "reserved_event": "run_reserved",
            "consumed_event": "run_consumed",
            "released_event": "run_released",
        }
    if key == "optimizer_trials":
        return {
            "reserved": "optimizer_trials_reserved",
            "consumed": "optimizer_trials_consumed",
            "released": "optimizer_trials_released",
            "reserved_event": "optimizer_trials_reserved",
            "consumed_event": "optimizer_trials_consumed",
            "released_event": "optimizer_trials_released",
        }
    raise ValueError(f"Unsupported metric key: {metric_key}")


async def reserve_usage(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    metric_key: str,
    amount: int,
    run_id: Optional[str],
    source: str,
    period_utc: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    cols = _metric_columns(metric_key)
    reservation_id = str(uuid.uuid4())
    period = str(period_utc or current_utc_period())
    payload = dict(metadata or {})
    payload["source"] = str(source)

    await conn.execute(
        """
        INSERT INTO monthly_usage_counters (
            user_id,
            period_utc,
            created_at,
            updated_at
        )
        VALUES ($1::uuid, $2, NOW(), NOW())
        ON CONFLICT (user_id, period_utc) DO NOTHING
        """,
        user_id,
        period,
    )

    await conn.execute(
        f"""
        UPDATE monthly_usage_counters
        SET {cols["reserved"]} = {cols["reserved"]} + $3,
            updated_at = NOW()
        WHERE user_id = $1::uuid
          AND period_utc = $2
        """,
        user_id,
        period,
        int(amount),
    )

    await conn.execute(
        """
        INSERT INTO usage_reservations (
            id,
            user_id,
            run_id,
            period_utc,
            metric_key,
            amount,
            consumed_amount,
            released_amount,
            status,
            source
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4,
            $5,
            $6,
            0,
            0,
            'reserved',
            $7
        )
        """,
        reservation_id,
        user_id,
        run_id,
        period,
        str(metric_key),
        int(amount),
        str(source),
    )

    await conn.execute(
        """
        INSERT INTO usage_events (
            user_id,
            run_id,
            reservation_id,
            period_utc,
            event_type,
            metric_key,
            delta,
            metadata_json
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4,
            $5,
            $6,
            $7,
            $8::jsonb
        )
        """,
        user_id,
        run_id,
        reservation_id,
        period,
        cols["reserved_event"],
        str(metric_key),
        int(amount),
        json.dumps(payload, ensure_ascii=True),
    )

    return reservation_id


async def consume_usage(
    conn: asyncpg.Connection,
    *,
    reservation_id: str,
    amount: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            run_id,
            period_utc,
            metric_key,
            amount,
            consumed_amount,
            released_amount,
            status
        FROM usage_reservations
        WHERE id = $1::uuid
        FOR UPDATE
        """,
        reservation_id,
    )
    if row is None:
        return 0

    total_amount = int(row["amount"] or 0)
    consumed_amount = int(row["consumed_amount"] or 0)
    released_amount = int(row["released_amount"] or 0)
    remaining = max(0, total_amount - consumed_amount - released_amount)
    if remaining <= 0:
        return 0

    delta = remaining if amount is None else min(remaining, max(0, int(amount)))
    if delta <= 0:
        return 0

    new_consumed = consumed_amount + delta
    is_finalized = (new_consumed + released_amount) >= total_amount
    next_status = "consumed" if is_finalized else "reserved"
    cols = _metric_columns(str(row["metric_key"]))

    await conn.execute(
        """
        UPDATE usage_reservations
        SET consumed_amount = $2,
            status = $3,
            updated_at = NOW()
        WHERE id = $1::uuid
        """,
        str(row["id"]),
        int(new_consumed),
        next_status,
    )

    await conn.execute(
        f"""
        UPDATE monthly_usage_counters
        SET {cols["consumed"]} = {cols["consumed"]} + $3,
            updated_at = NOW()
        WHERE user_id = $1::uuid
          AND period_utc = $2
        """,
        str(row["user_id"]),
        str(row["period_utc"]),
        int(delta),
    )

    await conn.execute(
        """
        INSERT INTO usage_events (
            user_id,
            run_id,
            reservation_id,
            period_utc,
            event_type,
            metric_key,
            delta,
            metadata_json
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4,
            $5,
            $6,
            $7,
            $8::jsonb
        )
        """,
        str(row["user_id"]),
        str(row["run_id"]) if row["run_id"] is not None else None,
        str(row["id"]),
        str(row["period_utc"]),
        cols["consumed_event"],
        str(row["metric_key"]),
        int(delta),
        json.dumps(dict(metadata or {}), ensure_ascii=True),
    )
    return int(delta)


async def release_usage(
    conn: asyncpg.Connection,
    *,
    reservation_id: str,
    amount: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            run_id,
            period_utc,
            metric_key,
            amount,
            consumed_amount,
            released_amount,
            status
        FROM usage_reservations
        WHERE id = $1::uuid
        FOR UPDATE
        """,
        reservation_id,
    )
    if row is None:
        return 0

    total_amount = int(row["amount"] or 0)
    consumed_amount = int(row["consumed_amount"] or 0)
    released_amount = int(row["released_amount"] or 0)
    remaining = max(0, total_amount - consumed_amount - released_amount)
    if remaining <= 0:
        return 0

    delta = remaining if amount is None else min(remaining, max(0, int(amount)))
    if delta <= 0:
        return 0

    new_released = released_amount + delta
    is_finalized = (consumed_amount + new_released) >= total_amount
    if is_finalized:
        next_status = "consumed" if consumed_amount > 0 else "released"
    else:
        next_status = "reserved"
    cols = _metric_columns(str(row["metric_key"]))

    await conn.execute(
        """
        UPDATE usage_reservations
        SET released_amount = $2,
            status = $3,
            updated_at = NOW()
        WHERE id = $1::uuid
        """,
        str(row["id"]),
        int(new_released),
        next_status,
    )

    await conn.execute(
        f"""
        UPDATE monthly_usage_counters
        SET {cols["released"]} = {cols["released"]} + $3,
            updated_at = NOW()
        WHERE user_id = $1::uuid
          AND period_utc = $2
        """,
        str(row["user_id"]),
        str(row["period_utc"]),
        int(delta),
    )

    await conn.execute(
        """
        INSERT INTO usage_events (
            user_id,
            run_id,
            reservation_id,
            period_utc,
            event_type,
            metric_key,
            delta,
            metadata_json
        )
        VALUES (
            $1::uuid,
            $2::uuid,
            $3::uuid,
            $4,
            $5,
            $6,
            $7,
            $8::jsonb
        )
        """,
        str(row["user_id"]),
        str(row["run_id"]) if row["run_id"] is not None else None,
        str(row["id"]),
        str(row["period_utc"]),
        cols["released_event"],
        str(row["metric_key"]),
        int(delta),
        json.dumps(dict(metadata or {}), ensure_ascii=True),
    )
    return int(delta)


def _is_system_failure(*, status_value: str, error_code: Optional[str]) -> bool:
    status_norm = str(status_value or "").strip().lower()
    if status_norm == "canceled":
        return True
    code = str(error_code or "").strip().upper()
    if status_norm == "failed" and code.startswith("WK-"):
        return True
    return False


def _extract_attempted_trials_from_optimizer_summary(artifacts: Sequence[ArtifactRef]) -> Optional[int]:
    summary_path = ""
    for artifact in list(artifacts or []):
        key = str(artifact.artifact_key or "").strip().lower()
        if key == "optimizer_summary":
            summary_path = str(artifact.artifact_path or "").strip()
            break
    if not summary_path:
        return None

    path = Path(summary_path).resolve()
    if not path.exists() or not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None

    candidate_keys = (
        "attempted_runs",
        "trial_runs_attempted",
        "attempted_trials",
    )
    for key in candidate_keys:
        value = payload.get(key)
        if isinstance(value, int):
            return max(0, int(value))

    campaign_payload = payload.get("campaign")
    if isinstance(campaign_payload, dict):
        value = campaign_payload.get("attempted_runs")
        if isinstance(value, int):
            return max(0, int(value))

    summary_payload = payload.get("summary")
    if isinstance(summary_payload, dict):
        value = summary_payload.get("attempted_runs")
        if isinstance(value, int):
            return max(0, int(value))
    return None


async def finalize_run_usage_from_terminal_event(
    conn: asyncpg.Connection,
    *,
    run_row: asyncpg.Record,
    status_value: str,
    error_code: Optional[str],
    artifacts: Sequence[ArtifactRef],
) -> None:
    run_reservation_id = str(run_row["usage_run_reservation_id"] or "").strip()
    optimizer_reservation_id = str(run_row["usage_optimizer_reservation_id"] or "").strip()
    if not run_reservation_id and not optimizer_reservation_id:
        return

    status_norm = str(status_value or "").strip().lower()
    is_system_failure = _is_system_failure(status_value=status_norm, error_code=error_code)

    if run_reservation_id:
        if status_norm == "completed":
            await consume_usage(
                conn,
                reservation_id=run_reservation_id,
                metadata={"reason": "run_completed"},
            )
        elif status_norm in {"failed", "canceled"}:
            if is_system_failure:
                await release_usage(
                    conn,
                    reservation_id=run_reservation_id,
                    metadata={"reason": "run_failed_system"},
                )
            else:
                await consume_usage(
                    conn,
                    reservation_id=run_reservation_id,
                    metadata={"reason": "run_failed_user"},
                )

    if not optimizer_reservation_id:
        return

    if status_norm == "canceled":
        await release_usage(
            conn,
            reservation_id=optimizer_reservation_id,
            metadata={"reason": "optimizer_canceled"},
        )
        return

    if status_norm == "failed" and is_system_failure:
        await release_usage(
            conn,
            reservation_id=optimizer_reservation_id,
            metadata={"reason": "optimizer_failed_system"},
        )
        return

    attempted_trials = _extract_attempted_trials_from_optimizer_summary(artifacts)
    if attempted_trials is None:
        await consume_usage(
            conn,
            reservation_id=optimizer_reservation_id,
            metadata={"reason": "optimizer_default_consume"},
        )
        return

    consumed = await consume_usage(
        conn,
        reservation_id=optimizer_reservation_id,
        amount=int(attempted_trials),
        metadata={"reason": "optimizer_trials_consumed", "attempted_trials": int(attempted_trials)},
    )
    if consumed < int(attempted_trials):
        # Reservation might be smaller than attempted value due to safety checks.
        return
    await release_usage(
        conn,
        reservation_id=optimizer_reservation_id,
        metadata={"reason": "optimizer_trials_release_remainder"},
    )
