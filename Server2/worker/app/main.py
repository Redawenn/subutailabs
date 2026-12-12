import asyncio
import json
import logging
import math
import re
import traceback
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

import asyncpg

from services.shared_contracts.feature_engine import (
    build_compiled_config_hash,
    decompress_compiled_run_config,
)
from services.shared_contracts.run_contracts import (
    ArtifactRef,
    RunDispatchMessage,
    RunEventMessage,
    utc_now_iso,
)

import os

from .config import WorkerSettings, load_settings
from .container_runner import EngineLogEvent, EngineStageEvent, cleanup_run_containers
from .engine_adapter import execute_engine_run
from .nats_bus import JetStreamConsumerSpec, JetStreamStreamSpec, NatsBus
from .preview_handler import handle_preview_request


def _live_enabled() -> bool:
    return str(os.getenv("WORKER_LIVE_ENABLED", "")).strip().lower() in {"1", "true", "yes", "on"}


logger = logging.getLogger("worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")

SENSITIVE_LOG_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]+"),
    re.compile(r"(?i)(access[_-]?token\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(refresh[_-]?token\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(secret\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)(password\s*[:=]\s*)[^\s,;]+"),
]
PAPERBROKER_PERF_UPDATE_TEXT = "paperbroker perf update"
PAPERBROKER_PERF_EVENT_MIN_INTERVAL_SECONDS = 1.0
WORKER_CLAIMED_PROGRESS = 5
CONFIG_SNAPSHOT_LOADED_PROGRESS = 10
CONFIG_HASH_VERIFIED_PROGRESS = 12
ENGINE_CONTAINER_STARTING_PROGRESS = 15
ENGINE_CONTAINER_READY_PROGRESS = 20
UPLOADING_PROGRESS = 90
COMPLETED_PROGRESS = 100

STAGE_TO_EVENT_DEFAULTS = {
    "dataset": {
        "event_type": "dataset_stage",
        "message": "Dataset stage update",
        "progress_pct": 25,
    },
    "training": {
        "event_type": "training_stage",
        "message": "Training stage update",
        "progress_pct": 45,
    },
    "backtest": {
        "event_type": "backtest_stage",
        "message": "Backtest stage update",
        "progress_pct": 75,
    },
}

WK_CFG_001 = "WK-CFG-001"
WK_CFG_002 = "WK-CFG-002"
WK_ENG_001 = "WK-ENG-001"
WK_RCV_001 = "WK-RCV-001"
WK_RCV_002 = "WK-RCV-002"
WK_RCV_003 = "WK-RCV-003"


class _RunDebugLogWriter:
    def __init__(self, *, path: Path, run_id: str):
        self.path = Path(path).resolve()
        self.run_id = str(run_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.touch()

    def log(
        self,
        *,
        level: str,
        source: str,
        event: str,
        message: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        timestamp_utc = utc_now_iso()
        level_norm = str(level or "info").strip().lower() or "info"
        source_norm = str(source or "worker").strip().lower() or "worker"
        event_norm = str(event or "event").strip() or "event"
        message_norm = str(message or "").replace("\r", " ").replace("\n", " ").strip()
        base = (
            f"timestamp_utc={timestamp_utc} "
            f"level={level_norm} "
            f"source={source_norm} "
            f"run_id={self.run_id} "
            f"event={event_norm} "
            f"message={json.dumps(message_norm, ensure_ascii=True)}"
        )
        extra_blob = ""
        if isinstance(extra, dict) and extra:
            try:
                extra_blob = " extra=" + json.dumps(extra, ensure_ascii=True, default=str, separators=(",", ":"))
            except Exception:
                extra_blob = " extra={\"serialization_error\":true}"
        try:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(base + extra_blob + "\n")
        except Exception:
            return

def _require_policy_section(config_payload: Dict[str, Any], section_name: str) -> Dict[str, Any]:
    section = config_payload.get(section_name)
    if not isinstance(section, dict):
        raise ValueError(f"Section '{section_name}' is required in the compiled config")
    return section


def _require_numeric(
    section: Dict[str, Any],
    field_name: str,
    *,
    allow_zero: bool = True,
) -> float:
    raw = section.get(field_name)
    if raw is None or raw == "":
        raise ValueError(f"Compiled config is missing a required field: {field_name}")
    try:
        value = float(raw)
    except Exception as exc:
        raise ValueError(f"Compiled config field has an invalid type: {field_name}") from exc
    if not math.isfinite(value):
        raise ValueError(f"Compiled config field value must be finite: {field_name}")
    if allow_zero:
        if value < 0.0:
            raise ValueError(f"Compiled config field value must not be negative: {field_name}")
    else:
        if value <= 0.0:
            raise ValueError(f"Compiled config field value must be positive: {field_name}")
    return float(value)


def _validate_required_execution_policy(config_payload: Dict[str, Any]) -> None:
    decision = _require_policy_section(config_payload, "decision")
    paperbroker = _require_policy_section(config_payload, "paperbroker")
    _require_policy_section(config_payload, "modeltrainer")

    _require_numeric(decision, "buffer_bps", allow_zero=True)
    _require_numeric(decision, "min_edge_score", allow_zero=True)
    _require_numeric(decision, "unc_floor_bps", allow_zero=False)
    _require_numeric(decision, "fee_bps", allow_zero=True)
    _require_numeric(decision, "spread_bps", allow_zero=True)
    _require_numeric(decision, "slippage_bps", allow_zero=True)

    # Required wallet (balance-based sizing) fields.
    _require_numeric(paperbroker, "initial_balance", allow_zero=False)
    _require_numeric(paperbroker, "equity_fraction", allow_zero=False)
    _require_numeric(paperbroker, "leverage", allow_zero=False)


class WorkerRuntime:
    def __init__(self, settings: WorkerSettings):
        self.settings = settings
        self._db_pool: Optional[asyncpg.Pool] = None
        self._nats = NatsBus(
            settings.nats_url,
            client_name=f"subutai-worker-{settings.worker_id}",
        )
        self._subscription = None
        self._preview_subscription = None
        self._tasks: set[asyncio.Task] = set()
        self._recovery_task: Optional[asyncio.Task] = None
        self._live_manager = None

    async def start(self):
        self._db_pool = await asyncpg.create_pool(
            dsn=self.settings.database_url,
            min_size=1,
            max_size=5,
            command_timeout=60,
        )
        await self._nats.connect()
        await self._nats.ensure_streams(
            [
                JetStreamStreamSpec(
                    name=self.settings.runs_dispatch_stream,
                    subject=self.settings.runs_dispatch_subject,
                    retention="workqueue",
                    max_age_seconds=self.settings.nats_stream_max_age_seconds,
                    duplicate_window_seconds=self.settings.nats_duplicate_window_seconds,
                ),
                JetStreamStreamSpec(
                    name=self.settings.runs_events_stream,
                    subject=self.settings.runs_events_subject_wildcard,
                    retention="limits",
                    max_age_seconds=self.settings.nats_stream_max_age_seconds,
                    duplicate_window_seconds=self.settings.nats_duplicate_window_seconds,
                ),
            ]
        )
        recovered_on_startup = await self._recover_interrupted_runs_on_startup()
        if recovered_on_startup > 0:
            logger.warning("Startup recovery applied: failed_run_count=%s", recovered_on_startup)
        self._subscription = await self._nats.subscribe(
            consumer=JetStreamConsumerSpec(
                subject=self.settings.runs_dispatch_subject,
                stream_name=self.settings.runs_dispatch_stream,
                durable_name=self.settings.runs_dispatch_consumer,
                queue_group=self.settings.worker_queue_group,
                ack_wait_seconds=self.settings.runs_dispatch_ack_wait_seconds,
                max_deliver=self.settings.runs_dispatch_max_deliver,
                max_ack_pending=self.settings.runs_dispatch_max_ack_pending,
            ),
            callback=self._on_message,
        )
        # Feature preview: not a separate service; this worker process also answers
        # preview requests over NATS core request/reply (close to the data, lightweight).
        self._preview_subscription = await self._nats.subscribe_core(
            self.settings.feature_preview_subject,
            queue=self.settings.feature_preview_queue,
            callback=self._on_preview_message,
        )
        # Live (forward) subsystem: only on the designated worker (WORKER_LIVE_ENABLED).
        # Shared SharedLiveDataHub + live.control.v1 listener; in-process, NOT Docker.
        if _live_enabled():
            from .live.live_session_manager import LiveSessionManager

            self._live_manager = LiveSessionManager(
                nats=self._nats, db_pool=self._db_pool, worker_id=self.settings.worker_id,
                workspace_dir=self.settings.docker_host_workspace_dir,
            )
            await self._live_manager.start()
            logger.info("Live subsystem enabled (WORKER_LIVE_ENABLED)")

        self._recovery_task = asyncio.create_task(
            self._recover_stale_running_runs_loop(),
            name="worker-stale-running-recovery",
        )
        logger.info(
            "Worker ready - dispatch_subject=%s, dispatch_stream=%s, dispatch_consumer=%s, "
            "events_subject_prefix=%s, events_subject_wildcard=%s, events_stream=%s, queue=%s, worker_id=%s, "
            "stale_timeout_seconds=%s, stale_recovery_interval_seconds=%s, stale_policy=%s, stale_requeue_max_attempts=%s",
            self.settings.runs_dispatch_subject,
            self.settings.runs_dispatch_stream,
            self.settings.runs_dispatch_consumer,
            self.settings.runs_events_subject,
            self.settings.runs_events_subject_wildcard,
            self.settings.runs_events_stream,
            self.settings.worker_queue_group,
            self.settings.worker_id,
            self.settings.stale_running_timeout_seconds,
            self.settings.stale_recovery_interval_seconds,
            self.settings.stale_recovery_policy,
            self.settings.stale_requeue_max_attempts,
        )

    async def stop(self):
        if self._live_manager is not None:
            try:
                await self._live_manager.stop()
            except Exception:
                pass
            self._live_manager = None

        if self._recovery_task is not None:
            self._recovery_task.cancel()
            await asyncio.gather(self._recovery_task, return_exceptions=True)
            self._recovery_task = None

        if self._subscription is not None:
            await self._subscription.unsubscribe()
            self._subscription = None

        if self._preview_subscription is not None:
            await self._preview_subscription.unsubscribe()
            self._preview_subscription = None

        if self._tasks:
            for task in list(self._tasks):
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks.clear()

        await self._nats.close()
        if self._db_pool is not None:
            await self._db_pool.close()
            self._db_pool = None

    async def serve_forever(self):
        await self.start()
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            await self.stop()

    async def _on_preview_message(self, msg):
        # Core NATS request/reply: cannot reply without a reply subject.
        if not getattr(msg, "reply", ""):
            return
        try:
            response = await asyncio.get_event_loop().run_in_executor(
                None, handle_preview_request, msg.data
            )
            await msg.respond(response)
        except Exception as exc:
            logger.warning("Preview request could not be processed: %s", exc)

    async def _on_message(self, msg):
        task = asyncio.create_task(self._process_message(msg))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _process_message(self, msg):
        try:
            dispatch = RunDispatchMessage.model_validate_json(msg.data.decode("utf-8"))
        except Exception as exc:
            logger.error("Dispatch parse error: %s", exc)
            await self._ack_message(msg)
            return
        fallback_run_artifact_dir = str(
            _build_fallback_run_artifact_dir(
                workspace_dir=self.settings.docker_host_workspace_dir,
                user_id=dispatch.user_id,
                run_id=dispatch.run_id,
            )
        )
        debug_log_path = (Path(fallback_run_artifact_dir) / "runtime" / "debug.log").resolve()
        debug_writer = _RunDebugLogWriter(path=debug_log_path, run_id=dispatch.run_id)
        debug_writer.log(
            level="info",
            source="worker",
            event="dispatch_received",
            message="Dispatch message received",
            extra={
                "dispatch_id": dispatch.dispatch_id,
                "user_id": dispatch.user_id,
                "config_hash": dispatch.config_hash,
            },
        )

        try:
            debug_writer.log(
                level="info",
                source="worker",
                event="claim_start",
                message="Attempting run claim",
            )
            claimed = await self._claim_run(run_id=dispatch.run_id, user_id=dispatch.user_id)
        except Exception as exc:
            debug_writer.log(
                level="error",
                source="worker",
                event="claim_failed",
                message="Run claim failed",
                extra={"error": str(exc), "traceback": traceback.format_exc(limit=20)},
            )
            logger.exception("Run claim DB error, the message will be retried: run_id=%s, err=%s", dispatch.run_id, exc)
            await self._nak_message(msg)
            return

        if not claimed:
            debug_writer.log(
                level="warning",
                source="worker",
                event="claim_skipped",
                message="Run already claimed or terminal",
            )
            logger.info("Run already claimed or terminal: run_id=%s", dispatch.run_id)
            await self._ack_message(msg)
            return

        try:
            last_event_sequence = await self._load_last_event_sequence(
                run_id=dispatch.run_id,
                user_id=dispatch.user_id,
            )
        except Exception as exc:
            logger.exception("last_event_sequence load error, the message will be retried: run_id=%s err=%s", dispatch.run_id, exc)
            await self._nak_message(msg)
            return

        next_event_sequence = int(last_event_sequence) + 1

        def _next_event_sequence() -> int:
            nonlocal next_event_sequence
            current = int(next_event_sequence)
            next_event_sequence += 1
            return current

        current_step = "worker"
        current_progress = WORKER_CLAIMED_PROGRESS
        fallback_artifacts = _collect_fallback_artifacts(
            workspace_dir=self.settings.docker_host_workspace_dir,
            user_id=dispatch.user_id,
            run_id=dispatch.run_id,
        )

        try:
            await self._publish_user_event(
                dispatch=dispatch,
                event_sequence=_next_event_sequence(),
                status="running",
                event_type="worker_claimed",
                step="worker",
                message="Worker claimed the run",
                progress_pct=WORKER_CLAIMED_PROGRESS,
            )
            debug_writer.log(
                level="info",
                source="worker",
                event="worker_claimed",
                message="Worker claimed the run",
            )
        except Exception as exc:
            logger.exception("worker_claimed event publish error, the message will be retried: run_id=%s err=%s", dispatch.run_id, exc)
            await self._nak_message(msg)
            return

        try:
            debug_writer.log(
                level="info",
                source="worker",
                event="config_load_start",
                message="Loading compiled run config",
            )
            config_payload = await self._load_compiled_run_config(
                run_id=dispatch.run_id,
                user_id=dispatch.user_id,
                expected_config_hash=dispatch.config_hash,
            )
            current_progress = max(current_progress, CONFIG_SNAPSHOT_LOADED_PROGRESS)
            await self._publish_user_event(
                dispatch=dispatch,
                event_sequence=_next_event_sequence(),
                status="running",
                event_type="config_snapshot_loaded",
                step="worker",
                message="Configuration snapshot loaded",
                progress_pct=CONFIG_SNAPSHOT_LOADED_PROGRESS,
            )
            current_progress = max(current_progress, CONFIG_HASH_VERIFIED_PROGRESS)
            await self._publish_user_event(
                dispatch=dispatch,
                event_sequence=_next_event_sequence(),
                status="running",
                event_type="config_hash_verified",
                step="worker",
                message="Configuration hash verified",
                progress_pct=CONFIG_HASH_VERIFIED_PROGRESS,
            )
        except Exception as exc:
            debug_writer.log(
                level="error",
                source="worker",
                event="config_load_failed",
                message="Compiled config snapshot load/verify failed",
                extra={"error": str(exc), "traceback": traceback.format_exc(limit=20)},
            )
            try:
                await self._publish_failed_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    error_code=WK_CFG_001,
                    safe_reason="Configuration snapshot could not be loaded or verified",
                    artifacts=fallback_artifacts,
                    progress_pct=current_progress,
                )
            finally:
                await self._ack_message(msg)
            return

        try:
            _validate_required_execution_policy(config_payload)
            debug_writer.log(
                level="info",
                source="worker",
                event="execution_policy_valid",
                message="Execution policy validation passed",
            )
        except Exception as exc:
            debug_writer.log(
                level="error",
                source="worker",
                event="execution_policy_invalid",
                message="Execution policy validation failed",
                extra={"error": str(exc), "traceback": traceback.format_exc(limit=20)},
            )
            try:
                await self._publish_failed_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    error_code=WK_CFG_002,
                    safe_reason="Execution policy config is missing or invalid",
                    artifacts=fallback_artifacts,
                    progress_pct=current_progress,
                )
            finally:
                await self._ack_message(msg)
            return

        heartbeat_task = asyncio.create_task(self._dispatch_heartbeat(msg, dispatch.run_id))
        try:
            current_progress = max(current_progress, ENGINE_CONTAINER_STARTING_PROGRESS)
            await self._publish_user_event(
                dispatch=dispatch,
                event_sequence=_next_event_sequence(),
                status="running",
                event_type="engine_container_starting",
                step="worker",
                message="Starting engine container",
                progress_pct=ENGINE_CONTAINER_STARTING_PROGRESS,
            )
            debug_writer.log(
                level="info",
                source="worker",
                event="engine_container_starting",
                message="Starting engine container",
            )

            try:
                log_counter = 0
                engine_ready_emitted = False
                last_paperbroker_perf_emit_monotonic: Optional[float] = None

                async def _emit_engine_ready_once():
                    nonlocal engine_ready_emitted, current_progress
                    if engine_ready_emitted:
                        return
                    engine_ready_emitted = True
                    current_progress = max(current_progress, ENGINE_CONTAINER_READY_PROGRESS)
                    await self._publish_user_event(
                        dispatch=dispatch,
                        event_sequence=_next_event_sequence(),
                        status="running",
                        event_type="engine_container_ready",
                        step="worker",
                        message="Engine container is ready",
                        progress_pct=ENGINE_CONTAINER_READY_PROGRESS,
                    )

                async def _emit_engine_log(log_event: EngineLogEvent):
                    nonlocal log_counter, last_paperbroker_perf_emit_monotonic
                    await _emit_engine_ready_once()
                    level = str(log_event.level or "info").lower()
                    message = _truncate_text(_sanitize_log_message(log_event.message), 1500)
                    if PAPERBROKER_PERF_UPDATE_TEXT in message.lower():
                        now_monotonic = asyncio.get_running_loop().time()
                        if (
                            last_paperbroker_perf_emit_monotonic is not None
                            and (now_monotonic - last_paperbroker_perf_emit_monotonic)
                            < PAPERBROKER_PERF_EVENT_MIN_INTERVAL_SECONDS
                        ):
                            return
                        last_paperbroker_perf_emit_monotonic = now_monotonic
                    log_counter += 1
                    debug_writer.log(
                        level=level if level in {"debug", "info", "warning", "error"} else "info",
                        source="engine",
                        event="engine_stream",
                        message=message,
                        extra={"stream": str(log_event.stream or ""), "line_seq": log_counter},
                    )

                async def _emit_stage(stage_event: EngineStageEvent):
                    nonlocal current_step, current_progress
                    await _emit_engine_ready_once()
                    mapped = _map_stage_event(stage_event)
                    if mapped is None:
                        debug_writer.log(
                            level="warning",
                            source="engine",
                            event="stage_marker_invalid",
                            message="Invalid stage marker received",
                            extra=stage_event.payload,
                        )
                        return
                    current_step = mapped["step"]
                    current_progress = max(current_progress, int(mapped["progress_pct"]))
                    debug_writer.log(
                        level="info",
                        source="engine",
                        event="stage_marker",
                        message=str(mapped["message"]),
                        extra={"step": current_step, "progress_pct": current_progress},
                    )
                    await self._publish_user_event(
                        dispatch=dispatch,
                        event_sequence=_next_event_sequence(),
                        status="running",
                        event_type=mapped["event_type"],
                        step=mapped["step"],
                        message=mapped["message"],
                        progress_pct=current_progress,
                    )

                summary = await execute_engine_run(
                    run_id=dispatch.run_id,
                    user_id=dispatch.user_id,
                    config_payload=config_payload,
                    settings=self.settings,
                    logger=logger,
                    on_log=_emit_engine_log,
                    on_stage=_emit_stage,
                )
                await _emit_engine_ready_once()
                debug_writer.log(
                    level="info",
                    source="worker",
                    event="engine_completed",
                    message="Engine container finished successfully",
                )
                allowed_run_root = Path(fallback_run_artifact_dir).resolve()
                artifacts = _collect_artifacts_from_summary(
                    summary,
                    allowed_run_root=allowed_run_root,
                    host_workspace_dir=self.settings.docker_host_workspace_dir,
                    container_workspace_dir=self.settings.docker_container_workspace_dir,
                    debug_writer=debug_writer,
                )

                current_step = "uploading_results"
                current_progress = max(current_progress, UPLOADING_PROGRESS)
                await self._publish_user_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    status="uploading_results",
                    event_type="uploading_results",
                    step="uploading_results",
                    message="Uploading results",
                    progress_pct=UPLOADING_PROGRESS,
                    artifacts=artifacts,
                )
                debug_writer.log(
                    level="info",
                    source="worker",
                    event="uploading_results",
                    message="Uploading results event published",
                )

                current_step = "completed"
                current_progress = COMPLETED_PROGRESS
                await self._publish_user_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    status="completed",
                    event_type="completed",
                    step="completed",
                    message="Run completed",
                    progress_pct=COMPLETED_PROGRESS,
                    artifacts=artifacts,
                )
                debug_writer.log(
                    level="info",
                    source="worker",
                    event="completed",
                    message="Completed event published",
                )
            except Exception as exc:
                fallback_artifacts = _collect_fallback_artifacts(
                    workspace_dir=self.settings.docker_host_workspace_dir,
                    user_id=dispatch.user_id,
                    run_id=dispatch.run_id,
                )
                debug_writer.log(
                    level="error",
                    source="worker",
                    event="engine_run_failed",
                    message=str(exc),
                    extra={"traceback": traceback.format_exc(limit=20), "failed_stage": current_step},
                )
                await self._publish_failed_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    error_code=WK_ENG_001,
                    safe_reason="Engine execution failed",
                    artifacts=fallback_artifacts,
                    progress_pct=current_progress,
                )
        except Exception as exc:
            debug_writer.log(
                level="error",
                source="worker",
                event="worker_runtime_failure",
                message=str(exc),
                extra={"traceback": traceback.format_exc(limit=20)},
            )
            logger.exception("Dispatch processing error (including event publish): run_id=%s err=%s", dispatch.run_id, exc)
            try:
                await self._publish_failed_event(
                    dispatch=dispatch,
                    event_sequence=_next_event_sequence(),
                    error_code=WK_RCV_001,
                    safe_reason="Worker runtime failed",
                    artifacts=_collect_fallback_artifacts(
                        workspace_dir=self.settings.docker_host_workspace_dir,
                        user_id=dispatch.user_id,
                        run_id=dispatch.run_id,
                    ),
                    progress_pct=current_progress,
                )
            except Exception as publish_exc:
                logger.exception(
                    "Worker runtime failure event publish error: run_id=%s err=%s",
                    dispatch.run_id,
                    publish_exc,
                )
        finally:
            heartbeat_task.cancel()
            await asyncio.gather(heartbeat_task, return_exceptions=True)
            await self._ack_message(msg)

    async def _claim_run(self, *, run_id: str, user_id: str) -> bool:
        if self._db_pool is None:
            return False
        async with self._db_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE runs
                SET status = 'running',
                    current_step = 'worker',
                    progress_pct = GREATEST(COALESCE(progress_pct, 0), 5),
                    display_message = 'Worker claimed the run',
                    started_at = COALESCE(started_at, NOW()),
                    updated_at = NOW()
                WHERE id = $1::uuid
                  AND user_id = $2::uuid
                  AND status IN ('queued', 'created')
                RETURNING id
                """,
                run_id,
                user_id,
            )
            return row is not None

    async def _load_last_event_sequence(self, *, run_id: str, user_id: str) -> int:
        if self._db_pool is None:
            raise RuntimeError("DB pool is not ready")
        async with self._db_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT last_event_sequence
                FROM runs
                WHERE id = $1::uuid
                  AND user_id = $2::uuid
                """,
                run_id,
                user_id,
            )
        if row is None:
            raise RuntimeError("run record not found")
        return int(row["last_event_sequence"] or 0)

    async def _load_compiled_run_config(
        self,
        *,
        run_id: str,
        user_id: str,
        expected_config_hash: str,
    ) -> Dict[str, Any]:
        if self._db_pool is None:
            raise RuntimeError("DB pool is not ready")

        async with self._db_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    r.user_id AS owner_user_id,
                    rc.compiled_run_config,
                    rc.compiled_encoding,
                    rc.config_hash
                FROM runs r
                JOIN run_configs rc ON rc.run_id = r.id
                WHERE r.id = $1::uuid
                """,
                run_id,
            )
        if row is None:
            raise RuntimeError("run_config record not found")

        owner_user_id = str(row["owner_user_id"] or "")
        if owner_user_id != str(user_id):
            raise RuntimeError("run user_id does not match dispatch user_id")

        blob = row["compiled_run_config"]
        if blob is None:
            raise RuntimeError("compiled_run_config is empty")
        encoding = str(row["compiled_encoding"] or "").strip()
        if not encoding:
            raise RuntimeError("compiled_encoding is empty")

        row_config_hash = str(row["config_hash"] or "").strip()
        expected_hash = str(expected_config_hash or "").strip()
        if expected_hash and row_config_hash and expected_hash != row_config_hash:
            raise RuntimeError("dispatch config_hash does not match DB config_hash")

        payload = decompress_compiled_run_config(bytes(blob), encoding=encoding)
        actual_hash = build_compiled_config_hash(payload)
        if expected_hash and actual_hash != expected_hash:
            raise RuntimeError("dispatch config_hash verification failed")
        if row_config_hash and actual_hash != row_config_hash:
            raise RuntimeError("DB config_hash verification failed")
        payload["config_hash"] = expected_hash or row_config_hash or actual_hash
        return payload

    async def _publish_event(self, event: RunEventMessage):
        subject = _build_run_events_subject(
            base_subject=self.settings.runs_events_subject,
            user_id=event.user_id,
            run_id=event.run_id,
        )
        await self._nats.publish_json(
            subject=subject,
            payload=event.model_dump(mode="python"),
            msg_id=event.event_id,
            stream=self.settings.runs_events_stream,
        )

    async def _publish_user_event(
        self,
        *,
        dispatch: RunDispatchMessage,
        event_sequence: int,
        status: str,
        event_type: str,
        step: str,
        message: str,
        progress_pct: Optional[int],
        artifacts: Optional[List[ArtifactRef]] = None,
    ):
        artifact_list = list(artifacts or [])
        if status in {"uploading_results", "completed", "failed"}:
            if not artifact_list:
                raise RuntimeError(f"artifacts must not be empty for {status} events")
        else:
            artifact_list = []
        await self._publish_event(
            RunEventMessage(
                event_id=str(uuid.uuid4()),
                run_id=dispatch.run_id,
                user_id=dispatch.user_id,
                event_sequence=int(event_sequence),
                status=status,
                type=event_type,
                step=step,
                message=message,
                progress_pct=progress_pct,
                timestamp=utc_now_iso(),
                artifacts=artifact_list,
            )
        )

    async def _publish_failed_event(
        self,
        *,
        dispatch: RunDispatchMessage,
        event_sequence: int,
        error_code: str,
        safe_reason: str,
        artifacts: Optional[List[ArtifactRef]] = None,
        progress_pct: Optional[int] = None,
    ):
        safe = _safe_error_message(safe_reason, fallback="Unknown reason")
        message = f"Run failed: {safe}"
        artifact_list = list(artifacts or [])
        if not artifact_list:
            raise RuntimeError("artifacts must not be empty for failed events")
        await self._publish_event(
            RunEventMessage(
                event_id=str(uuid.uuid4()),
                run_id=dispatch.run_id,
                user_id=dispatch.user_id,
                event_sequence=int(event_sequence),
                status="failed",
                type="failed",
                step="failed",
                message=message,
                progress_pct=progress_pct,
                timestamp=utc_now_iso(),
                error_code=error_code,
                error_message=message,
                artifacts=artifact_list,
            )
        )

    async def _dispatch_heartbeat(self, msg, run_id: str):
        interval = max(1.0, float(self.settings.runs_dispatch_in_progress_interval_seconds))
        while True:
            await asyncio.sleep(interval)
            try:
                await msg.in_progress()
                await self._touch_running_heartbeat(run_id=run_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Dispatch in_progress error: run_id=%s err=%s", run_id, exc)
                return

    async def _touch_running_heartbeat(self, *, run_id: str):
        if self._db_pool is None:
            return
        try:
            async with self._db_pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE runs
                    SET updated_at = NOW()
                    WHERE id = $1::uuid
                      AND status IN ('running', 'uploading_results')
                    """,
                    run_id,
                )
        except Exception as exc:
            logger.warning("Run heartbeat DB update error: run_id=%s err=%s", run_id, exc)

    async def _recover_interrupted_runs_on_startup(self) -> int:
        if self._db_pool is None:
            return 0

        async with self._db_pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id
                FROM runs
                WHERE status IN ('running', 'uploading_results')
                ORDER BY updated_at ASC
                """
            )

        if not rows:
            return 0

        recovered = 0
        for row in rows:
            run_id = str(row["id"])
            user_id = str(row["user_id"])
            try:
                await cleanup_run_containers(run_id=run_id, logger=logger)
            except Exception as cleanup_exc:
                logger.warning(
                    "Startup recovery container cleanup error: run_id=%s err=%s",
                    run_id,
                    cleanup_exc,
                )

            try:
                changed = await self._fail_run_with_event(
                    run_id=run_id,
                    user_id=user_id,
                    expected_statuses=["running", "uploading_results"],
                    error_code=WK_RCV_002,
                    safe_reason="Run was recovered as failed during worker startup",
                )
                if changed:
                    recovered += 1
            except Exception as recovery_exc:
                logger.warning("Startup recovery fail event publish error: run_id=%s err=%s", run_id, recovery_exc)

        return recovered

    async def _fail_run_with_event(
        self,
        *,
        run_id: str,
        user_id: str,
        expected_statuses: List[str],
        error_code: str,
        safe_reason: str,
    ) -> bool:
        if self._db_pool is None:
            return False

        expected = [str(status).strip() for status in expected_statuses if str(status).strip()]
        if not expected:
            return False

        async with self._db_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT status, progress_pct, last_event_sequence
                FROM runs
                WHERE id = $1::uuid
                  AND user_id = $2::uuid
                  AND status = ANY($3::text[])
                """,
                run_id,
                user_id,
                expected,
            )
        if row is None:
            return False

        _ensure_fallback_artifact_snapshot(
            workspace_dir=self.settings.docker_host_workspace_dir,
            user_id=user_id,
            run_id=run_id,
        )
        artifacts = _collect_fallback_artifacts(
            workspace_dir=self.settings.docker_host_workspace_dir,
            user_id=user_id,
            run_id=run_id,
        )
        progress_pct = int(row["progress_pct"] or 0)
        dispatch = RunDispatchMessage(
            dispatch_id=f"recovery-{uuid.uuid4()}",
            run_id=run_id,
            user_id=user_id,
            config_hash="recovery",
            created_at=utc_now_iso(),
        )
        await self._publish_failed_event(
            dispatch=dispatch,
            event_sequence=int(row["last_event_sequence"] or 0) + 1,
            error_code=error_code,
            safe_reason=safe_reason,
            artifacts=artifacts,
            progress_pct=progress_pct,
        )
        return True

    async def _recover_stale_running_runs_loop(self):
        interval = max(1.0, float(self.settings.stale_recovery_interval_seconds))
        while True:
            await asyncio.sleep(interval)
            try:
                recovered = await self._mark_stale_running_runs()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Stale recovery loop error: %s", exc)
                continue

            if recovered > 0:
                logger.warning("Stale recovery applied: recovered_run_count=%s", recovered)

    async def _mark_stale_running_runs(self) -> int:
        if self._db_pool is None:
            return 0

        timeout_seconds = max(1.0, float(self.settings.stale_running_timeout_seconds))
        async with self._db_pool.acquire() as conn:
            stale_rows = await conn.fetch(
                """
                SELECT r.id, r.user_id
                FROM runs r
                WHERE r.status IN ('running', 'uploading_results')
                  AND r.updated_at < (NOW() - ($1::double precision * INTERVAL '1 second'))
                ORDER BY r.updated_at ASC
                """,
                timeout_seconds,
            )
        if not stale_rows:
            return 0

        processed = 0
        for row in stale_rows:
            run_id = str(row["id"])
            user_id = str(row["user_id"])
            try:
                await cleanup_run_containers(run_id=run_id, logger=logger)
            except Exception as cleanup_exc:
                logger.warning("Stale recovery container cleanup error: run_id=%s err=%s", run_id, cleanup_exc)

            try:
                changed = await self._fail_run_with_event(
                    run_id=run_id,
                    user_id=user_id,
                    expected_statuses=["running", "uploading_results"],
                    error_code=WK_RCV_003,
                    safe_reason="Run was marked failed due to stale timeout",
                )
                if changed:
                    processed += 1
            except Exception as recovery_exc:
                logger.warning("Stale recovery fail event publish error: run_id=%s err=%s", run_id, recovery_exc)

        return int(processed)

    async def _ack_message(self, msg):
        try:
            await msg.ack()
        except Exception as exc:
            logger.warning("Dispatch ack error: %s", exc)

    async def _nak_message(self, msg):
        try:
            await msg.nak(delay=1.0)
        except Exception as exc:
            logger.warning("Dispatch nak error: %s", exc)


def _map_stage_event(stage_event: EngineStageEvent) -> Optional[Dict[str, Any]]:
    step = str(stage_event.step or "").strip().lower()
    if step not in STAGE_TO_EVENT_DEFAULTS:
        return None
    defaults = STAGE_TO_EVENT_DEFAULTS[step]
    payload = dict(stage_event.payload or {})
    message = (
        str(stage_event.message or "").strip()
        or str(payload.get("message") or "").strip()
        or str(defaults["message"])
    )
    event_type = str(payload.get("event_type") or "").strip() or str(defaults["event_type"])
    progress_pct = stage_event.progress_pct
    if progress_pct is None:
        progress_raw = payload.get("progress_pct")
        try:
            progress_pct = int(progress_raw) if progress_raw is not None else int(defaults["progress_pct"])
        except Exception:
            progress_pct = int(defaults["progress_pct"])
    progress_pct = max(0, min(100, int(progress_pct)))
    return {
        "step": step,
        "event_type": event_type,
        "message": message,
        "progress_pct": progress_pct,
    }


def _safe_error_message(message: str, *, fallback: str) -> str:
    raw = str(message or "").replace("\n", " ").replace("\r", " ").strip()
    normalized = re.sub(r"\s+", " ", raw)
    if not normalized:
        normalized = str(fallback)
    return _truncate_text(normalized, 220)


def _add_artifact_if_exists(
    artifacts: List[ArtifactRef],
    *,
    artifact_key: str,
    artifact_path: str,
    artifact_type: str,
    metadata: Optional[Dict] = None,
):
    if not artifact_path:
        return
    path = Path(artifact_path).resolve()
    if not path.exists():
        return

    size_bytes = path.stat().st_size if path.is_file() else None
    artifacts.append(
        ArtifactRef(
            artifact_key=artifact_key,
            artifact_path=str(path),
            artifact_type=artifact_type,
            size_bytes=size_bytes,
            metadata=metadata or {},
        )
    )


def _infer_artifact_type(path: Path, default_type: str = "file") -> str:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return "parquet"
    if suffix == ".csv":
        return "csv"
    if suffix == ".json":
        return "json"
    if suffix in {".jsonl", ".ndjson"}:
        return "jsonl"
    if suffix == ".lgb":
        return "model_file"
    return default_type


def _add_artifact_auto_type(
    artifacts: List[ArtifactRef],
    *,
    artifact_key: str,
    artifact_path: str,
    default_type: str = "file",
    metadata: Optional[Dict] = None,
):
    raw = str(artifact_path or "").strip()
    if not raw:
        return
    resolved = Path(raw).resolve()
    _add_artifact_if_exists(
        artifacts,
        artifact_key=artifact_key,
        artifact_path=str(resolved),
        artifact_type=_infer_artifact_type(resolved, default_type),
        metadata=metadata,
    )


def _is_path_within_root(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _resolve_safe_artifact_path(
    *,
    raw_path: str,
    host_workspace_dir: str,
    container_workspace_dir: str,
    allowed_run_root: Path,
    debug_writer: Optional[_RunDebugLogWriter],
    artifact_key: str,
) -> str:
    raw = str(raw_path or "").strip()
    if not raw:
        return ""

    mapped = _map_container_path_to_host_path(
        raw_path=raw,
        host_workspace_dir=host_workspace_dir,
        container_workspace_dir=container_workspace_dir,
    )
    mapped_raw = str(mapped or "").strip()
    if not mapped_raw:
        if debug_writer is not None:
            debug_writer.log(
                level="warning",
                source="worker",
                event="path_reject",
                message="Artifact path rejected (outside container root)",
                extra={"artifact_key": artifact_key},
            )
        return ""

    candidate = Path(mapped_raw).resolve()
    if not _is_path_within_root(candidate, allowed_run_root):
        if debug_writer is not None:
            debug_writer.log(
                level="warning",
                source="worker",
                event="path_reject",
                message="Artifact path rejected (outside run root)",
                extra={"artifact_key": artifact_key},
            )
        return ""
    return str(candidate)


def _collect_artifacts_from_summary(
    summary: Dict[str, Any],
    *,
    allowed_run_root: Path,
    host_workspace_dir: str,
    container_workspace_dir: str,
    debug_writer: Optional[_RunDebugLogWriter] = None,
) -> List[ArtifactRef]:
    artifacts: List[ArtifactRef] = []

    def _safe(raw_path: str, artifact_key: str) -> str:
        return _resolve_safe_artifact_path(
            raw_path=raw_path,
            host_workspace_dir=host_workspace_dir,
            container_workspace_dir=container_workspace_dir,
            allowed_run_root=allowed_run_root,
            debug_writer=debug_writer,
            artifact_key=artifact_key,
        )

    _add_artifact_auto_type(
        artifacts,
        artifact_key="run_artifacts",
        artifact_path=str(allowed_run_root.resolve()),
        default_type="run_dir",
    )
    _add_artifact_auto_type(
        artifacts,
        artifact_key="debug_log",
        artifact_path=str((allowed_run_root / "runtime" / "debug.log").resolve()),
        default_type="text",
    )

    for artifact_key, summary_field, default_type in [
        ("model_summary", "model_summary_path", "json"),
        ("prediction_summary", "prediction_summary_path", "json"),
        ("decision_summary", "decision_summary_path", "json"),
        ("backtest_summary", "backtest_summary_path", "json"),
        ("broker_summary", "broker_summary_path", "json"),
        ("equity_curve", "equity_curve_path", "json"),
        ("wallet_summary", "wallet_summary_path", "json"),
    ]:
        _add_artifact_auto_type(
            artifacts,
            artifact_key=artifact_key,
            artifact_path=_safe(str(summary.get(summary_field) or ""), artifact_key),
            default_type=default_type,
        )

    for artifact_key, summary_field, default_type in [
        ("used_data_artifact_root", "used_data_artifact_root", "used_data_dir"),
        ("model_artifact_root", "model_artifact_root", "model_root_dir"),
        ("optimizer_artifact_root", "optimizer_artifact_root", "optimizer_root_dir"),
        ("paperbroker_artifact_root", "paperbroker_artifact_root", "paperbroker_root_dir"),
    ]:
        _add_artifact_auto_type(
            artifacts,
            artifact_key=artifact_key,
            artifact_path=_safe(str(summary.get(summary_field) or ""), artifact_key),
            default_type=default_type,
        )

    dataset = summary.get("dataset")
    if isinstance(dataset, dict):
        for scope in ("training", "backtest"):
            scope_payload = dataset.get(scope)
            if not isinstance(scope_payload, dict):
                continue

            dataset_dir = _safe(str(scope_payload.get("dataset_artifact_dir") or ""), f"{scope}_dataset_artifacts")
            _add_artifact_auto_type(
                artifacts,
                artifact_key=f"{scope}_dataset_artifacts",
                artifact_path=dataset_dir,
                default_type="dataset_dir",
                metadata={"dataset_scope": scope},
            )
            if dataset_dir:
                dataset_root = Path(dataset_dir).resolve()
                files = [("run_summary.json", "run_summary")]
                if scope == "training":
                    files.extend(
                        [
                            ("label_config.json", "label_config"),
                            ("label_manifest.json", "label_manifest"),
                            ("label_summary.json", "label_summary"),
                        ]
                    )
                for file_name, key_suffix in files:
                    _add_artifact_auto_type(
                        artifacts,
                        artifact_key=f"{scope}_dataset_{key_suffix}",
                        artifact_path=str(dataset_root / file_name),
                        metadata={"dataset_scope": scope},
                    )
            _add_artifact_auto_type(
                artifacts,
                artifact_key=f"{scope}_dataset_primary",
                artifact_path=_safe(str(scope_payload.get("dataset_path") or ""), f"{scope}_dataset_primary"),
                default_type="dataset_file",
                metadata={"dataset_scope": scope},
            )
            _add_artifact_auto_type(
                artifacts,
                artifact_key=f"{scope}_dataset_labeled",
                artifact_path=_safe(str(scope_payload.get("labeled_dataset_path") or ""), f"{scope}_dataset_labeled"),
                default_type="dataset_file",
                metadata={"dataset_scope": scope},
            )
            _add_artifact_auto_type(
                artifacts,
                artifact_key=f"{scope}_dataset_features",
                artifact_path=_safe(str(scope_payload.get("features_dataset_path") or ""), f"{scope}_dataset_features"),
                default_type="dataset_file",
                metadata={"dataset_scope": scope},
            )

    modeltrainer = summary.get("modeltrainer")
    if isinstance(modeltrainer, dict):
        model_dir = _safe(str(modeltrainer.get("artifact_dir") or ""), "model_artifacts")
        _add_artifact_if_exists(
            artifacts,
            artifact_key="model_artifacts",
            artifact_path=model_dir,
            artifact_type="model_dir",
        )
        if model_dir:
            model_root = Path(model_dir).resolve()
            _add_artifact_if_exists(
                artifacts,
                artifact_key="model_ret",
                artifact_path=str(model_root / "model_ret.lgb"),
                artifact_type="model_file",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="model_unc",
                artifact_path=str(model_root / "model_unc.lgb"),
                artifact_type="model_file",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="model_cls",
                artifact_path=str(model_root / "model_cls.lgb"),
                artifact_type="model_file",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="oof_predictions",
                artifact_path=str(model_root / "oof_predictions.parquet"),
                artifact_type="parquet",
            )
            for file_name, artifact_key in [
                ("shap_ret_oof.parquet", "shap_ret_oof"),
                ("shap_unc_oof.parquet", "shap_unc_oof"),
                ("feature_manifest.json", "feature_manifest"),
                ("train_report.json", "train_report"),
                ("model_meta.json", "model_meta"),
                ("shap_report.json", "shap_report"),
            ]:
                _add_artifact_auto_type(
                    artifacts,
                    artifact_key=artifact_key,
                    artifact_path=str(model_root / file_name),
                )

        _add_artifact_auto_type(
            artifacts,
            artifact_key="optimizer_campaign_dir",
            artifact_path=_safe(str(modeltrainer.get("campaign_dir") or ""), "optimizer_campaign_dir"),
            default_type="optimizer_dir",
        )
        for field_name, artifact_key in [
            ("best_models_file", "optimizer_best_models"),
            ("runs_file", "optimizer_runs"),
            ("summary_file", "optimizer_summary"),
            ("pareto_file", "optimizer_pareto"),
            ("timeframe_report_file", "optimizer_timeframe_report"),
        ]:
            _add_artifact_auto_type(
                artifacts,
                artifact_key=artifact_key,
                artifact_path=_safe(str(modeltrainer.get(field_name) or ""), artifact_key),
                default_type="optimizer_file",
            )

    paperbroker = summary.get("paperbroker")
    if isinstance(paperbroker, dict):
        paper_dir_raw = ""
        stats = paperbroker.get("stats")
        if isinstance(stats, dict):
            paper_dir_raw = str(stats.get("session_dir") or "").strip()
        if not paper_dir_raw:
            setup = paperbroker.get("setup")
            if isinstance(setup, dict):
                artifact_root = str(setup.get("artifact_root") or "").strip()
                session_id = str(setup.get("session_id") or "").strip()
                if artifact_root and session_id:
                    paper_dir_raw = str((Path(artifact_root) / session_id).resolve())

        paper_dir = _safe(paper_dir_raw, "paperbroker_artifacts")
        _add_artifact_if_exists(
            artifacts,
            artifact_key="paperbroker_artifacts",
            artifact_path=paper_dir,
            artifact_type="paperbroker_dir",
        )
        if paper_dir:
            paper_root = Path(paper_dir).resolve()
            _add_artifact_if_exists(
                artifacts,
                artifact_key="paperbroker_fills",
                artifact_path=str(paper_root / "fills.parquet"),
                artifact_type="parquet",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="paperbroker_trades_closed",
                artifact_path=str(paper_root / "trades_closed.parquet"),
                artifact_type="parquet",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="paperbroker_positions",
                artifact_path=str(paper_root / "positions_timeline.parquet"),
                artifact_type="parquet",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="paperbroker_price_series",
                artifact_path=str(paper_root / "price_series.parquet"),
                artifact_type="parquet",
            )
            _add_artifact_if_exists(
                artifacts,
                artifact_key="paperbroker_wallet_timeline",
                artifact_path=str(paper_root / "wallet_timeline.parquet"),
                artifact_type="parquet",
            )

    return artifacts


def _sanitize_path_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip()).strip("._")
    return token or "na"


def _map_container_path_to_host_path(
    *,
    raw_path: str,
    host_workspace_dir: str,
    container_workspace_dir: str,
) -> str:
    raw = str(raw_path or "").strip()
    if not raw:
        return raw

    normalized = raw.replace("\\", "/")
    container_root = str(PurePosixPath(container_workspace_dir or "/workspace")).replace("\\", "/")
    if not container_root.startswith("/"):
        container_root = f"/{container_root}"
    container_root = container_root.rstrip("/") or "/"

    rel: Optional[str] = None
    if normalized == container_root:
        rel = ""
    elif normalized.startswith(f"{container_root}/"):
        rel = normalized[len(container_root) + 1 :]
    if rel is None:
        if normalized.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", raw):
            return ""
        return raw

    host_root = Path(host_workspace_dir).resolve()
    if not rel:
        return str(host_root)

    parts = [part for part in rel.split("/") if part and part not in {".", ".."}]
    return str((host_root.joinpath(*parts)).resolve())


def _build_fallback_run_artifact_dir(*, workspace_dir: str, user_id: str, run_id: str) -> Path:
    workspace = Path(workspace_dir).resolve()
    safe_user = _sanitize_path_token(user_id)
    safe_run = _sanitize_path_token(run_id)
    return (workspace / "artifacts" / "users" / safe_user / "runs" / safe_run).resolve()


def _ensure_fallback_artifact_snapshot(*, workspace_dir: str, user_id: str, run_id: str) -> Path:
    run_dir = _build_fallback_run_artifact_dir(workspace_dir=workspace_dir, user_id=user_id, run_id=run_id)
    runtime_dir = (run_dir / "runtime").resolve()
    runtime_dir.mkdir(parents=True, exist_ok=True)
    debug_log_path = (runtime_dir / "debug.log").resolve()
    if not debug_log_path.exists():
        debug_log_path.touch()
    return run_dir


def _collect_fallback_artifacts(*, workspace_dir: str, user_id: str, run_id: str) -> List[ArtifactRef]:
    artifacts: List[ArtifactRef] = []
    run_dir = _ensure_fallback_artifact_snapshot(workspace_dir=workspace_dir, user_id=user_id, run_id=run_id)
    _add_artifact_auto_type(
        artifacts,
        artifact_key="run_artifacts",
        artifact_path=str(run_dir),
        default_type="run_dir",
    )
    _add_artifact_auto_type(
        artifacts,
        artifact_key="debug_log",
        artifact_path=str(run_dir / "runtime" / "debug.log"),
        default_type="text",
    )
    for artifact_key, child_dir, default_type in [
        ("used_data_artifact_root", "used_data", "used_data_dir"),
        ("model_artifact_root", "models", "model_root_dir"),
        ("optimizer_artifact_root", "optimizer", "optimizer_root_dir"),
        ("paperbroker_artifact_root", "paperbroker", "paperbroker_root_dir"),
    ]:
        _add_artifact_auto_type(
            artifacts,
            artifact_key=artifact_key,
            artifact_path=str(run_dir / child_dir),
            default_type=default_type,
        )
    return artifacts


def _sanitize_subject_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "").strip())
    return token or "na"


def _build_run_events_subject(*, base_subject: str, user_id: str, run_id: str) -> str:
    prefix = str(base_subject or "").strip().rstrip(".")
    return f"{prefix}.{_sanitize_subject_token(user_id)}.{_sanitize_subject_token(run_id)}"


def _sanitize_log_message(message: str) -> str:
    raw = str(message or "")
    sanitized = raw
    for pattern in SENSITIVE_LOG_PATTERNS:
        sanitized = pattern.sub(r"\1***", sanitized)
    return sanitized


def _truncate_text(message: str, max_len: int) -> str:
    raw = str(message or "").strip()
    if len(raw) <= max_len:
        return raw
    return f"{raw[: max_len - 3]}..."


async def _main():
    settings = load_settings()
    runtime = WorkerRuntime(settings)
    await runtime.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        logger.info("Worker stopped")
