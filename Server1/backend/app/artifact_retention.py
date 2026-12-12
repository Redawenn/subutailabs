from __future__ import annotations

import asyncio
import logging
import re
import shutil
from pathlib import Path
from typing import Optional

import asyncpg


SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9_.-]+")
TERMINAL_STATUSES = ("completed", "failed", "canceled")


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


class ArtifactRetentionCleaner:
    def __init__(
        self,
        *,
        pool: asyncpg.Pool,
        artifacts_root_dir: str,
        poll_interval_seconds: float = 300.0,
        batch_size: int = 20,
    ):
        self._pool = pool
        self._artifacts_root = Path(artifacts_root_dir).resolve()
        self._poll_interval_seconds = max(5.0, float(poll_interval_seconds))
        self._batch_size = max(1, int(batch_size))
        self._logger = logging.getLogger("server1.artifact_retention")
        self._stop_event = asyncio.Event()
        self._task: Optional[asyncio.Task] = None

    async def start(self):
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="artifact-retention-cleaner")
        self._logger.info(
            "Artifact retention cleaner started: root=%s interval=%ss batch=%s",
            str(self._artifacts_root),
            self._poll_interval_seconds,
            self._batch_size,
        )

    async def stop(self):
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self._logger.info("Artifact retention cleaner stopped")

    async def _run_loop(self):
        while not self._stop_event.is_set():
            try:
                cleaned = await self._cleanup_batch()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._logger.exception("Artifact retention loop error: %s", exc)
                cleaned = 0

            if cleaned <= 0:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval_seconds)
                except asyncio.TimeoutError:
                    continue

    async def _cleanup_batch(self) -> int:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, artifact_root_path
                FROM runs
                WHERE status = ANY($1::text[])
                  AND artifact_deleted_at IS NULL
                  AND artifact_expires_at IS NOT NULL
                  AND artifact_expires_at <= NOW()
                ORDER BY artifact_expires_at ASC
                LIMIT $2
                """,
                list(TERMINAL_STATUSES),
                self._batch_size,
            )
        if not rows:
            return 0

        processed = 0
        for row in rows:
            run_id = str(row["id"])
            user_id = str(row["user_id"])
            root_raw = str(row["artifact_root_path"] or "").strip()
            fs_deleted = False
            if root_raw:
                root_path = Path(root_raw).resolve()
                if (
                    _is_path_within_root(root_path, self._artifacts_root)
                    and _is_expected_run_root(root_path, user_id=user_id, run_id=run_id)
                ):
                    try:
                        if root_path.exists():
                            shutil.rmtree(root_path)
                        fs_deleted = True
                    except Exception as exc:
                        self._logger.warning(
                            "Artifact directory delete failed: run_id=%s path=%s err=%s",
                            run_id,
                            str(root_path),
                            exc,
                        )
                else:
                    self._logger.warning(
                        "Artifact root rejected by safety policy: run_id=%s path=%s",
                        run_id,
                        root_raw,
                    )

            async with self._pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        """
                        DELETE FROM run_artifacts
                        WHERE run_id = $1::uuid
                        """,
                        run_id,
                    )
                    await conn.execute(
                        """
                        UPDATE runs
                        SET artifact_deleted_at = NOW(),
                            artifact_root_path = NULL,
                            model_summary_path = NULL,
                            backtest_summary_path = NULL,
                            prediction_summary_path = NULL,
                            decision_summary_path = NULL,
                            broker_summary_path = NULL,
                            equity_curve_path = NULL,
                            wallet_summary_path = NULL,
                            debug_log_path = NULL,
                            updated_at = NOW()
                        WHERE id = $1::uuid
                          AND artifact_deleted_at IS NULL
                        """,
                        run_id,
                    )
            processed += 1
            self._logger.info(
                "Artifact retention cleanup applied: run_id=%s filesystem_deleted=%s",
                run_id,
                fs_deleted,
            )
        return int(processed)

