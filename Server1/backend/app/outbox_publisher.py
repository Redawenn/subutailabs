import asyncio
import logging
from typing import Optional

import asyncpg

from .services.usage_accounting import finalize_run_usage_from_terminal_event
from .utils.json_utils import parse_json_dict_lenient


class DispatchOutboxPublisher:
    def __init__(
        self,
        *,
        pool: asyncpg.Pool,
        nats_bus,
        dispatch_subject: str,
        dispatch_stream: str,
        poll_interval_seconds: float = 1.0,
        batch_size: int = 20,
        max_attempts: int = 10,
        retry_backoff_base_seconds: float = 1.0,
        retry_backoff_max_seconds: float = 30.0,
    ):
        self._pool = pool
        self._nats_bus = nats_bus
        self._dispatch_subject = str(dispatch_subject)
        self._dispatch_stream = str(dispatch_stream)
        self._poll_interval_seconds = max(0.2, float(poll_interval_seconds))
        self._batch_size = max(1, int(batch_size))
        self._max_attempts = max(1, int(max_attempts))
        self._retry_backoff_base_seconds = max(0.2, float(retry_backoff_base_seconds))
        self._retry_backoff_max_seconds = max(
            self._retry_backoff_base_seconds,
            float(retry_backoff_max_seconds),
        )
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._logger = logging.getLogger("server1.dispatch_outbox")

    async def start(self):
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="dispatch-outbox-publisher")
        self._logger.info(
            "Dispatch outbox publisher started - subject=%s stream=%s",
            self._dispatch_subject,
            self._dispatch_stream,
        )

    async def stop(self):
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self._logger.info("Dispatch outbox publisher stopped")

    async def _run_loop(self):
        while not self._stop_event.is_set():
            try:
                published_count = await self._publish_pending_batch()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._logger.exception("Dispatch outbox loop error: %s", exc)
                published_count = 0

            if published_count <= 0:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval_seconds)
                except asyncio.TimeoutError:
                    continue

    async def _publish_pending_batch(self) -> int:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    o.id,
                    o.dispatch_payload_json,
                    o.publish_attempts,
                    r.status AS run_status
                FROM dispatch_outbox o
                JOIN runs r ON r.id = o.run_id
                WHERE o.status = 'pending'
                ORDER BY o.created_at ASC
                LIMIT $1
                """,
                self._batch_size,
            )

        if not rows:
            return 0

        published_count = 0
        for row in rows:
            outbox_id = str(row["id"])
            publish_attempts = int(row["publish_attempts"] or 0)
            run_status = str(row["run_status"] or "").strip().lower()
            if run_status not in {"queued", "created"}:
                await self._mark_failed(
                    outbox_id=outbox_id,
                    attempts=publish_attempts + 1,
                    error_message=f"Run is not eligible for dispatch (status={run_status})",
                    force_failed=True,
                )
                continue
            payload = parse_json_dict_lenient(row["dispatch_payload_json"])
            if not isinstance(payload, dict):
                await self._mark_failed(
                    outbox_id=outbox_id,
                    attempts=publish_attempts + 1,
                    error_message="dispatch_payload_json must be a dict",
                    force_failed=True,
                )
                continue

            msg_id = str(payload.get("dispatch_id") or "").strip() or outbox_id
            try:
                await self._nats_bus.publish_json(
                    subject=self._dispatch_subject,
                    payload=payload,
                    msg_id=msg_id,
                    stream=self._dispatch_stream,
                )
            except Exception as exc:
                next_attempts = publish_attempts + 1
                force_failed = next_attempts >= self._max_attempts
                await self._mark_failed(
                    outbox_id=outbox_id,
                    attempts=next_attempts,
                    error_message=str(exc),
                    force_failed=force_failed,
                )
                if not force_failed:
                    backoff = min(
                        self._retry_backoff_base_seconds * (2 ** max(0, next_attempts - 1)),
                        self._retry_backoff_max_seconds,
                    )
                    await asyncio.sleep(backoff)
                continue

            async with self._pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE dispatch_outbox
                    SET status = 'published',
                        publish_attempts = $2,
                        last_error = NULL,
                        published_at = NOW()
                    WHERE id = $1::uuid
                    """,
                    outbox_id,
                    publish_attempts + 1,
                )
            published_count += 1

        return published_count

    async def _mark_failed(
        self,
        *,
        outbox_id: str,
        attempts: int,
        error_message: str,
        force_failed: bool,
    ):
        next_status = "failed" if force_failed else "pending"
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                outbox_row = await conn.fetchrow(
                    """
                    UPDATE dispatch_outbox
                    SET status = $2,
                        publish_attempts = $3,
                        last_error = $4
                    WHERE id = $1::uuid
                    RETURNING run_id, user_id
                    """,
                    outbox_id,
                    next_status,
                    int(attempts),
                    str(error_message or ""),
                )
                if outbox_row is None:
                    return
                if force_failed:
                    run_id = str(outbox_row["run_id"])
                    user_id = str(outbox_row["user_id"])
                    run_failed_row = await conn.fetchrow(
                        """
                        UPDATE runs
                        SET status = 'failed',
                            current_step = 'failed',
                            progress_pct = COALESCE(progress_pct, 0),
                            display_message = 'Run failed: Dispatch publish failed',
                            finished_at = COALESCE(finished_at, NOW()),
                            error_message = $2,
                            last_event_sequence = last_event_sequence + 1,
                            updated_at = NOW()
                        WHERE id = $1::uuid
                          AND status IN ('created', 'queued')
                        RETURNING
                            id,
                            user_id,
                            progress_pct,
                            last_event_sequence,
                            usage_run_reservation_id,
                            usage_optimizer_reservation_id
                        """,
                        run_id,
                        str(error_message or "Dispatch publish failed"),
                    )
                    if run_failed_row is not None:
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
                                progress_pct,
                                error_code,
                                error_message
                            )
                            VALUES (
                                $1,
                                $2,
                                $3::uuid,
                                $4::uuid,
                                'failed',
                                'failed',
                                'failed',
                                $5,
                                $6,
                                'WK-POL-001',
                                $7
                            )
                            ON CONFLICT (event_id) DO NOTHING
                            """,
                            f"outbox-failed-{outbox_id}",
                            int(run_failed_row["last_event_sequence"] or 1),
                            run_id,
                            user_id,
                            "Run failed: Dispatch publish failed",
                            int(run_failed_row["progress_pct"] or 0),
                            str(error_message or "Dispatch publish failed"),
                        )
                        await finalize_run_usage_from_terminal_event(
                            conn,
                            run_row=run_failed_row,
                            status_value="failed",
                            error_code="WK-POL-001",
                            artifacts=[],
                        )
        self._logger.warning(
            "Dispatch publish error - outbox_id=%s status=%s attempts=%s err=%s",
            outbox_id,
            next_status,
            attempts,
            error_message,
        )
