import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import asyncpg
import pandas as pd

from services.shared_contracts.run_contracts import ArtifactRef, RunEventMessage

from .nats_bus import JetStreamConsumerSpec
from .repositories import insert_worker_event, replace_run_trade_rows_from_df, upsert_worker_artifacts
from .services.usage_accounting import finalize_run_usage_from_terminal_event

TERMINAL_STATUSES = {"completed", "failed", "canceled"}
STEP_RANK = {
    "queued": 0,
    "worker": 1,
    "dataset": 2,
    "training": 3,
    "backtest": 4,
    "uploading_results": 5,
    "completed": 6,
    "failed": 6,
    "canceled": 6,
}
SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9_.-]+")


class WorkerEventConsumer:
    def __init__(
        self,
        *,
        pool: asyncpg.Pool,
        nats_bus,
        subject: str,
        stream_name: str,
        durable_name: str,
        queue_group: str,
        ack_wait_seconds: float,
        max_deliver: int,
        max_ack_pending: int,
    ):
        self._pool = pool
        self._nats_bus = nats_bus
        self._subject = subject
        self._stream_name = stream_name
        self._durable_name = durable_name
        self._queue_group = queue_group.strip()
        self._ack_wait_seconds = ack_wait_seconds
        self._max_deliver = max_deliver
        self._max_ack_pending = max_ack_pending
        self._subscription = None
        self._logger = logging.getLogger("server1.worker_events")

    async def start(self):
        self._subscription = await self._nats_bus.subscribe(
            consumer=JetStreamConsumerSpec(
                subject=self._subject,
                stream_name=self._stream_name,
                durable_name=self._durable_name,
                queue_group=self._queue_group or None,
                ack_wait_seconds=self._ack_wait_seconds,
                max_deliver=self._max_deliver,
                max_ack_pending=self._max_ack_pending,
            ),
            callback=self._on_message,
        )
        self._logger.info(
            "Listening to worker events: subject=%s, stream=%s, durable=%s, queue=%s",
            self._subject,
            self._stream_name,
            self._durable_name,
            self._queue_group or "-",
        )

    async def stop(self):
        if self._subscription is not None:
            await self._subscription.unsubscribe()
            self._subscription = None

    async def _on_message(self, msg):
        try:
            event = RunEventMessage.model_validate_json(msg.data.decode("utf-8"))
        except Exception as exc:
            self._logger.error("Worker event parse error: %s", exc)
            await self._ack_message(msg)
            return

        try:
            await self._apply_event(event)
        except Exception as exc:
            self._logger.exception("Worker event DB apply error: %s", exc)
            await self._nak_message(msg)
            return

        await self._ack_message(msg)

    async def _apply_event(self, event: RunEventMessage):
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                run_row = await conn.fetchrow(
                    """
                    SELECT
                        id,
                        user_id,
                        status,
                        current_step,
                        progress_pct,
                        last_event_sequence,
                        artifact_root_path,
                        usage_run_reservation_id,
                        usage_optimizer_reservation_id,
                        artifact_retention_days_at_creation,
                        artifact_expires_at
                    FROM runs
                    WHERE id = $1::uuid
                    FOR UPDATE
                    """,
                    event.run_id,
                )
                if run_row is None:
                    self._logger.warning("Unknown run event received: run_id=%s", event.run_id)
                    return
                if str(run_row["user_id"]) != event.user_id:
                    self._logger.warning(
                        "Run user does not match event user, event skipped: run_id=%s run_user_id=%s event_user_id=%s",
                        event.run_id,
                        run_row["user_id"],
                        event.user_id,
                    )
                    return

                run_status = str(run_row["status"] or "").strip().lower()
                if run_status in TERMINAL_STATUSES and event.status not in TERMINAL_STATUSES:
                    self._logger.warning(
                        "Late non-terminal event ignored for terminal run: run_id=%s run_status=%s event_status=%s",
                        event.run_id,
                        run_status,
                        event.status,
                    )
                    return

                last_event_sequence = int(run_row["last_event_sequence"] or 0)
                if int(event.event_sequence) <= last_event_sequence:
                    self._logger.info(
                        "Event ignored by sequence guard: run_id=%s event_sequence=%s last_event_sequence=%s",
                        event.run_id,
                        event.event_sequence,
                        last_event_sequence,
                    )
                    return

                normalized_artifacts = _validate_and_normalize_artifacts(
                    event=event,
                    run_row=run_row,
                    logger=self._logger,
                )
                if normalized_artifacts is None:
                    self._logger.warning(
                        "Event ignored by artifact path security check: run_id=%s event_id=%s",
                        event.run_id,
                        event.event_id,
                    )
                    return

                safe_event = event.model_copy(update={"artifacts": normalized_artifacts})

                inserted = await insert_worker_event(conn, safe_event)
                if not inserted:
                    self._logger.info("Duplicate event skipped: event_id=%s", event.event_id)
                    return

                if safe_event.artifacts:
                    await upsert_worker_artifacts(
                        conn,
                        safe_event.run_id,
                        [artifact.model_dump(mode="python") for artifact in safe_event.artifacts],
                    )

                await self._apply_run_projection(conn, safe_event, run_row=run_row)
                if safe_event.status in TERMINAL_STATUSES:
                    await _refresh_run_trade_rows_from_event_artifacts(
                        conn,
                        run_id=safe_event.run_id,
                        user_id=safe_event.user_id,
                        artifacts=list(safe_event.artifacts or []),
                    )
                    await finalize_run_usage_from_terminal_event(
                        conn,
                        run_row=run_row,
                        status_value=safe_event.status,
                        error_code=safe_event.error_code,
                        artifacts=list(safe_event.artifacts or []),
                    )
                await self._maybe_create_notification(conn, safe_event)

    async def _apply_run_projection(self, conn: asyncpg.Connection, event: RunEventMessage, *, run_row: asyncpg.Record):
        current_step = str(run_row["current_step"] or "").strip().lower()
        current_step_rank = STEP_RANK.get(current_step, -1)
        incoming_step_rank = STEP_RANK.get(str(event.step or "").strip().lower(), -1)

        current_progress_raw = run_row["progress_pct"]
        current_progress = int(current_progress_raw) if current_progress_raw is not None else None
        incoming_progress = int(event.progress_pct) if event.progress_pct is not None else None

        should_project = True
        if incoming_step_rank < current_step_rank:
            should_project = False
        if (
            should_project
            and incoming_progress is not None
            and current_progress is not None
            and incoming_progress < current_progress
        ):
            should_project = False

        started = event.status in {"running", "uploading_results", "completed", "failed"}
        finished = event.status in {"completed", "failed", "canceled"}
        error_message = event.error_message if event.status == "failed" else None

        update_paths = _resolve_run_projection_paths(event)
        if not should_project:
            await conn.execute(
                """
                UPDATE runs
                SET last_event_sequence = $2,
                    updated_at = NOW()
                WHERE id = $1::uuid
                """,
                event.run_id,
                int(event.event_sequence),
            )
            return

        await conn.execute(
            """
            UPDATE runs
            SET status = $2,
                current_step = $3,
                progress_pct = COALESCE($4, progress_pct),
                display_message = $5,
                error_message = $6,
                started_at = CASE WHEN $7 THEN COALESCE(started_at, NOW()) ELSE started_at END,
                finished_at = CASE WHEN $8 THEN COALESCE(finished_at, NOW()) ELSE finished_at END,
                artifact_root_path = COALESCE($9, artifact_root_path),
                backtest_summary_path = COALESCE($10, backtest_summary_path),
                prediction_summary_path = COALESCE($11, prediction_summary_path),
                decision_summary_path = COALESCE($12, decision_summary_path),
                broker_summary_path = COALESCE($13, broker_summary_path),
                equity_curve_path = COALESCE($14, equity_curve_path),
                debug_log_path = COALESCE($15, debug_log_path),
                model_summary_path = COALESCE($16, model_summary_path),
                wallet_summary_path = COALESCE($17, wallet_summary_path),
                last_event_sequence = $18,
                updated_at = NOW()
            WHERE id = $1::uuid
            """,
            event.run_id,
            event.status,
            event.step,
            event.progress_pct,
            event.message,
            error_message,
            started,
            finished,
            update_paths.get("artifact_root_path"),
            update_paths.get("backtest_summary_path"),
            update_paths.get("prediction_summary_path"),
            update_paths.get("decision_summary_path"),
            update_paths.get("broker_summary_path"),
            update_paths.get("equity_curve_path"),
            update_paths.get("debug_log_path"),
            update_paths.get("model_summary_path"),
            update_paths.get("wallet_summary_path"),
            int(event.event_sequence),
        )

        if (
            finished
            and run_row["artifact_expires_at"] is None
            and run_row["artifact_retention_days_at_creation"] is not None
        ):
            retention_days = int(run_row["artifact_retention_days_at_creation"] or 0)
            retention_days = max(0, retention_days)
            expires_at = datetime.now(timezone.utc) + timedelta(days=retention_days)
            await conn.execute(
                """
                UPDATE runs
                SET artifact_expires_at = COALESCE(artifact_expires_at, $2),
                    updated_at = NOW()
                WHERE id = $1::uuid
                """,
                event.run_id,
                expires_at,
            )

    async def _maybe_create_notification(self, conn: asyncpg.Connection, event: RunEventMessage):
        if event.status not in {"completed", "failed", "canceled"}:
            return
        run_row = await conn.fetchrow(
            """
            SELECT run_name, notify_on_completion
            FROM runs
            WHERE id = $1::uuid
            """,
            event.run_id,
        )
        if run_row is None or not bool(run_row["notify_on_completion"]):
            return

        title_by_status = {
            "completed": "Run completed",
            "failed": "Run failed",
            "canceled": "Run canceled",
        }
        run_name = str(run_row["run_name"] or event.run_id)
        title = title_by_status.get(event.status, "Run finished")
        message = event.error_message or event.message or f"{run_name} reached {event.status}"
        await conn.execute(
            """
            INSERT INTO notifications (user_id, run_id, type, title, message)
            VALUES ($1::uuid, $2::uuid, $3, $4, $5)
            ON CONFLICT (run_id, type) DO NOTHING
            """,
            event.user_id,
            event.run_id,
            f"run_{event.status}",
            title,
            f"{run_name}: {message}",
        )

    async def _ack_message(self, msg):
        try:
            await msg.ack()
        except Exception as exc:
            self._logger.warning("Worker event ack error: %s", exc)

    async def _nak_message(self, msg):
        try:
            await msg.nak(delay=1.0)
        except Exception as exc:
            self._logger.warning("Worker event nak error: %s", exc)


def _resolve_run_projection_paths(event: RunEventMessage) -> Dict[str, str]:
    resolved: Dict[str, str] = {}

    artifact_key_to_column = {
        "run_artifacts": "artifact_root_path",
        "model_summary": "model_summary_path",
        "backtest_summary": "backtest_summary_path",
        "prediction_summary": "prediction_summary_path",
        "decision_summary": "decision_summary_path",
        "broker_summary": "broker_summary_path",
        "equity_curve": "equity_curve_path",
        "wallet_summary": "wallet_summary_path",
        "debug_log": "debug_log_path",
    }
    for artifact in list(event.artifacts or []):
        key = str(artifact.artifact_key or "").strip()
        path = str(artifact.artifact_path or "").strip()
        if not key or not path:
            continue
        column_name = artifact_key_to_column.get(key)
        if column_name is None:
            continue
        resolved[column_name] = str(Path(path).expanduser().resolve())

    return resolved


async def _refresh_run_trade_rows_from_event_artifacts(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    user_id: str,
    artifacts: List[ArtifactRef],
) -> int:
    artifact_path_raw = ""
    for artifact in artifacts:
        if str(artifact.artifact_key or "").strip().lower() == "paperbroker_trades_closed":
            artifact_path_raw = str(artifact.artifact_path or "").strip()
            break
    if not artifact_path_raw:
        return 0

    run_root_row = await conn.fetchrow(
        "SELECT artifact_root_path FROM runs WHERE id = $1::uuid AND user_id = $2::uuid",
        run_id,
        user_id,
    )
    run_root_raw = str(run_root_row["artifact_root_path"] or "").strip() if run_root_row is not None else ""
    if not run_root_raw:
        return 0
    run_root = Path(run_root_raw).resolve()
    trade_path = Path(artifact_path_raw).resolve()
    if not trade_path.exists() or not trade_path.is_file():
        return 0
    if not _is_path_within_root(trade_path, run_root):
        return 0

    try:
        df = pd.read_parquet(trade_path)
    except Exception:
        return 0
    # Canonical ingest (ms timestamps + explainability columns) lives in repositories;
    # it is the same function as the lazy-query (pull) path, so timestamp units/columns cannot diverge.
    return await replace_run_trade_rows_from_df(conn, run_id=run_id, user_id=user_id, df=df)


def _is_path_within_root(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _safe_token(value: str) -> str:
    token = SAFE_TOKEN_RE.sub("_", str(value or "").strip()).strip("._")
    return token or "na"


def _is_path_within_root(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _is_expected_run_root(path: Path, *, user_id: str, run_id: str) -> bool:
    expected_suffix = [
        "artifacts",
        "users",
        _safe_token(user_id),
        "runs",
        _safe_token(run_id),
    ]
    parts = [str(part).casefold() for part in path.resolve().parts]
    suffix = [part.casefold() for part in expected_suffix]
    if len(parts) < len(suffix):
        return False
    return parts[-len(suffix) :] == suffix


def _resolve_allowed_run_root(*, event: RunEventMessage, run_row: asyncpg.Record) -> Optional[Path]:
    try:
        db_root_raw = str(run_row["artifact_root_path"] or "").strip()
    except Exception:
        db_root_raw = ""
    if db_root_raw:
        db_root = Path(db_root_raw).expanduser().resolve()
        if (
            _is_expected_run_root(db_root, user_id=event.user_id, run_id=event.run_id)
            and db_root.exists()
            and db_root.is_dir()
        ):
            return db_root

    for artifact in list(event.artifacts or []):
        if str(artifact.artifact_key or "").strip().lower() != "run_artifacts":
            continue
        raw = str(artifact.artifact_path or "").strip()
        if not raw:
            continue
        candidate = Path(raw).expanduser().resolve()
        if (
            _is_expected_run_root(candidate, user_id=event.user_id, run_id=event.run_id)
            and candidate.exists()
            and candidate.is_dir()
        ):
            return candidate
    return None


def _validate_and_normalize_artifacts(
    *,
    event: RunEventMessage,
    run_row: asyncpg.Record,
    logger: logging.Logger,
) -> Optional[List[ArtifactRef]]:
    artifacts = list(event.artifacts or [])
    if not artifacts:
        return []

    allowed_root = _resolve_allowed_run_root(event=event, run_row=run_row)
    if allowed_root is None:
        logger.warning(
            "Artifact run root could not be verified: run_id=%s event_id=%s",
            event.run_id,
            event.event_id,
        )
        return None

    normalized: List[ArtifactRef] = []
    for artifact in artifacts:
        raw_path = str(artifact.artifact_path or "").strip()
        if not raw_path:
            logger.warning(
                "Artifact path is empty: run_id=%s event_id=%s artifact_key=%s",
                event.run_id,
                event.event_id,
                artifact.artifact_key,
            )
            return None
        resolved = Path(raw_path).expanduser().resolve()
        if not _is_path_within_root(resolved, allowed_root):
            logger.warning(
                "Artifact path is outside the run root: run_id=%s event_id=%s artifact_key=%s",
                event.run_id,
                event.event_id,
                artifact.artifact_key,
            )
            return None
        normalized.append(artifact.model_copy(update={"artifact_path": str(resolved)}))
    return normalized
