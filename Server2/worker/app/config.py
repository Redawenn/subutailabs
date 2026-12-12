import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


@dataclass(frozen=True)
class WorkerSettings:
    database_url: str
    nats_url: str
    runs_dispatch_subject: str
    runs_dispatch_stream: str
    runs_dispatch_consumer: str
    runs_dispatch_ack_wait_seconds: float
    runs_dispatch_max_deliver: int
    runs_dispatch_max_ack_pending: int
    runs_dispatch_in_progress_interval_seconds: float
    stale_running_timeout_seconds: float
    stale_recovery_interval_seconds: float
    stale_recovery_policy: str
    stale_requeue_max_attempts: int
    runs_events_subject: str
    runs_events_stream: str
    nats_stream_max_age_seconds: float
    nats_duplicate_window_seconds: float
    worker_queue_group: str
    worker_id: str
    docker_image: str
    docker_host_workspace_dir: str
    docker_container_workspace_dir: str
    docker_network: str
    docker_cpus: Optional[float]
    docker_memory_mb: Optional[int]
    docker_pids_limit: Optional[int]
    engine_log_level: str
    runs_events_subject_wildcard: str
    feature_preview_subject: str
    feature_preview_queue: str


def _parse_optional_float(raw: str) -> Optional[float]:
    raw = str(raw or "").strip()
    if not raw:
        return None
    return float(raw)


def _parse_optional_int(raw: str) -> Optional[int]:
    raw = str(raw or "").strip()
    if not raw:
        return None
    return int(raw)


def load_settings() -> WorkerSettings:
    service_root = Path(__file__).resolve().parents[1]
    repo_root = Path(__file__).resolve().parents[3]
    load_dotenv(service_root / ".env", override=False)
    load_dotenv(service_root / ".env.example", override=False)
    load_dotenv(Path.cwd() / ".env", override=False)

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")

    nats_url = os.getenv("NATS_URL", "nats://127.0.0.1:4222").strip()
    runs_dispatch_subject = os.getenv("RUNS_DISPATCH_SUBJECT", "runs.dispatch.v1").strip()
    runs_dispatch_stream = os.getenv("RUNS_DISPATCH_STREAM", "RUNS_DISPATCH").strip()
    runs_dispatch_consumer = os.getenv("RUNS_DISPATCH_CONSUMER", "worker-runs-dispatch-v1").strip()
    if not runs_dispatch_consumer:
        raise RuntimeError("RUNS_DISPATCH_CONSUMER is required")
    dispatch_ack_wait_raw = os.getenv("RUNS_DISPATCH_ACK_WAIT_SECONDS", "900").strip()
    dispatch_max_deliver_raw = os.getenv("RUNS_DISPATCH_MAX_DELIVER", "-1").strip()
    dispatch_max_ack_pending_raw = os.getenv("RUNS_DISPATCH_MAX_ACK_PENDING", "1024").strip()
    in_progress_interval_raw = os.getenv("RUNS_DISPATCH_IN_PROGRESS_INTERVAL_SECONDS", "30").strip()
    stale_timeout_raw = os.getenv("WORKER_STALE_RUNNING_TIMEOUT_SECONDS", "1800").strip()
    stale_recovery_interval_raw = os.getenv("WORKER_STALE_RECOVERY_INTERVAL_SECONDS", "30").strip()
    stale_recovery_policy = os.getenv("WORKER_STALE_RECOVERY_POLICY", "fail").strip().lower()
    stale_requeue_max_attempts_raw = os.getenv("WORKER_STALE_REQUEUE_MAX_ATTEMPTS", "0").strip()
    runs_events_subject = os.getenv("RUNS_EVENTS_SUBJECT", "runs.events.v1").strip()
    runs_events_subject_prefix = runs_events_subject[:-2] if runs_events_subject.endswith(".>") else runs_events_subject
    runs_events_stream = os.getenv("RUNS_EVENTS_STREAM", "RUNS_EVENTS").strip()

    try:
        runs_dispatch_ack_wait_seconds = float(dispatch_ack_wait_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_DISPATCH_ACK_WAIT_SECONDS must be a number") from exc
    if runs_dispatch_ack_wait_seconds <= 0:
        raise RuntimeError("RUNS_DISPATCH_ACK_WAIT_SECONDS must be positive")

    try:
        runs_dispatch_max_deliver = int(dispatch_max_deliver_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_DISPATCH_MAX_DELIVER must be an integer") from exc
    if runs_dispatch_max_deliver == 0 or runs_dispatch_max_deliver < -1:
        raise RuntimeError("RUNS_DISPATCH_MAX_DELIVER must be -1 or positive")

    try:
        runs_dispatch_max_ack_pending = int(dispatch_max_ack_pending_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_DISPATCH_MAX_ACK_PENDING must be an integer") from exc
    if runs_dispatch_max_ack_pending == 0 or runs_dispatch_max_ack_pending < -1:
        raise RuntimeError("RUNS_DISPATCH_MAX_ACK_PENDING must be -1 or positive")

    try:
        runs_dispatch_in_progress_interval_seconds = float(in_progress_interval_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_DISPATCH_IN_PROGRESS_INTERVAL_SECONDS must be a number") from exc
    if runs_dispatch_in_progress_interval_seconds <= 0:
        raise RuntimeError("RUNS_DISPATCH_IN_PROGRESS_INTERVAL_SECONDS must be positive")

    try:
        stale_running_timeout_seconds = float(stale_timeout_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_STALE_RUNNING_TIMEOUT_SECONDS must be a number") from exc
    if stale_running_timeout_seconds <= 0:
        raise RuntimeError("WORKER_STALE_RUNNING_TIMEOUT_SECONDS must be positive")

    try:
        stale_recovery_interval_seconds = float(stale_recovery_interval_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_STALE_RECOVERY_INTERVAL_SECONDS must be a number") from exc
    if stale_recovery_interval_seconds <= 0:
        raise RuntimeError("WORKER_STALE_RECOVERY_INTERVAL_SECONDS must be positive")

    if stale_recovery_policy != "fail":
        raise RuntimeError("WORKER_STALE_RECOVERY_POLICY can only be fail")

    try:
        stale_requeue_max_attempts = int(stale_requeue_max_attempts_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_STALE_REQUEUE_MAX_ATTEMPTS must be an integer") from exc
    if stale_requeue_max_attempts != 0:
        raise RuntimeError("WORKER_STALE_REQUEUE_MAX_ATTEMPTS must be 0 in clean-cutover mode")

    stream_max_age_raw = os.getenv("NATS_STREAM_MAX_AGE_SECONDS", "86400").strip()
    try:
        nats_stream_max_age_seconds = float(stream_max_age_raw)
    except ValueError as exc:
        raise RuntimeError("NATS_STREAM_MAX_AGE_SECONDS must be a number") from exc
    if nats_stream_max_age_seconds <= 0:
        raise RuntimeError("NATS_STREAM_MAX_AGE_SECONDS must be positive")

    duplicate_window_raw = os.getenv("NATS_DUPLICATE_WINDOW_SECONDS", "120").strip()
    try:
        nats_duplicate_window_seconds = float(duplicate_window_raw)
    except ValueError as exc:
        raise RuntimeError("NATS_DUPLICATE_WINDOW_SECONDS must be a number") from exc
    if nats_duplicate_window_seconds < 0:
        raise RuntimeError("NATS_DUPLICATE_WINDOW_SECONDS must not be negative")

    worker_queue_group_raw = os.getenv("WORKER_QUEUE_GROUP", "").strip()
    worker_queue_group = worker_queue_group_raw or runs_dispatch_consumer
    if worker_queue_group != runs_dispatch_consumer:
        raise RuntimeError(
            "WORKER_QUEUE_GROUP and RUNS_DISPATCH_CONSUMER must be the same "
            f"(WORKER_QUEUE_GROUP={worker_queue_group}, RUNS_DISPATCH_CONSUMER={runs_dispatch_consumer})"
        )
    worker_id = os.getenv("WORKER_ID", "").strip() or f"{socket.gethostname()}-worker"

    docker_image = os.getenv("WORKER_DOCKER_IMAGE", "subutai-engine:latest").strip()
    docker_host_workspace_dir = os.getenv("WORKER_DOCKER_HOST_WORKSPACE_DIR", str(repo_root)).strip()
    docker_container_workspace_dir = os.getenv("WORKER_DOCKER_CONTAINER_WORKSPACE_DIR", "/workspace").strip()
    docker_network = os.getenv("WORKER_DOCKER_NETWORK", "").strip()

    docker_cpus_raw = os.getenv("WORKER_DOCKER_CPUS", "").strip()
    try:
        docker_cpus = _parse_optional_float(docker_cpus_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_DOCKER_CPUS must be a number or left empty") from exc
    if docker_cpus is not None and docker_cpus <= 0:
        raise RuntimeError("WORKER_DOCKER_CPUS must be positive")

    docker_memory_raw = os.getenv("WORKER_DOCKER_MEMORY_MB", "").strip()
    try:
        docker_memory_mb = _parse_optional_int(docker_memory_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_DOCKER_MEMORY_MB must be an integer or left empty") from exc
    if docker_memory_mb is not None and docker_memory_mb <= 0:
        raise RuntimeError("WORKER_DOCKER_MEMORY_MB must be positive")

    docker_pids_raw = os.getenv("WORKER_DOCKER_PIDS_LIMIT", "").strip()
    try:
        docker_pids_limit = _parse_optional_int(docker_pids_raw)
    except ValueError as exc:
        raise RuntimeError("WORKER_DOCKER_PIDS_LIMIT must be an integer or left empty") from exc
    if docker_pids_limit is not None and docker_pids_limit <= 0:
        raise RuntimeError("WORKER_DOCKER_PIDS_LIMIT must be positive")

    engine_log_level = os.getenv("WORKER_ENGINE_LOG_LEVEL", "DEBUG").strip().upper()
    if engine_log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise RuntimeError("WORKER_ENGINE_LOG_LEVEL must be DEBUG/INFO/WARNING/ERROR/CRITICAL")

    runs_events_subject_wildcard = f"{runs_events_subject_prefix}.>"

    feature_preview_subject = os.getenv("FEATURE_PREVIEW_SUBJECT", "feature.preview.request.v1").strip()
    feature_preview_queue = os.getenv("FEATURE_PREVIEW_QUEUE", "preview-workers").strip()

    return WorkerSettings(
        database_url=database_url,
        nats_url=nats_url,
        runs_dispatch_subject=runs_dispatch_subject,
        runs_dispatch_stream=runs_dispatch_stream,
        runs_dispatch_consumer=runs_dispatch_consumer,
        runs_dispatch_ack_wait_seconds=runs_dispatch_ack_wait_seconds,
        runs_dispatch_max_deliver=runs_dispatch_max_deliver,
        runs_dispatch_max_ack_pending=runs_dispatch_max_ack_pending,
        runs_dispatch_in_progress_interval_seconds=runs_dispatch_in_progress_interval_seconds,
        stale_running_timeout_seconds=stale_running_timeout_seconds,
        stale_recovery_interval_seconds=stale_recovery_interval_seconds,
        stale_recovery_policy=stale_recovery_policy,
        stale_requeue_max_attempts=stale_requeue_max_attempts,
        runs_events_subject=runs_events_subject_prefix,
        runs_events_stream=runs_events_stream,
        nats_stream_max_age_seconds=nats_stream_max_age_seconds,
        nats_duplicate_window_seconds=nats_duplicate_window_seconds,
        worker_queue_group=worker_queue_group,
        worker_id=worker_id,
        docker_image=docker_image,
        docker_host_workspace_dir=docker_host_workspace_dir,
        docker_container_workspace_dir=docker_container_workspace_dir,
        docker_network=docker_network,
        docker_cpus=docker_cpus,
        docker_memory_mb=docker_memory_mb,
        docker_pids_limit=docker_pids_limit,
        engine_log_level=engine_log_level,
        runs_events_subject_wildcard=runs_events_subject_wildcard,
        feature_preview_subject=feature_preview_subject,
        feature_preview_queue=feature_preview_queue,
    )
