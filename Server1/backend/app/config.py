import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Server1Settings:
    database_url: str
    nats_url: str
    runs_dispatch_subject: str
    runs_dispatch_stream: str
    runs_events_subject: str
    runs_events_stream: str
    runs_events_consumer: str
    runs_events_queue_group: str
    runs_events_ack_wait_seconds: float
    runs_events_max_deliver: int
    runs_events_max_ack_pending: int
    nats_stream_max_age_seconds: float
    nats_duplicate_window_seconds: float
    clerk_jwks_url: str
    clerk_jwt_issuer: str
    clerk_jwt_audience: tuple[str, ...]
    clerk_authorized_parties: tuple[str, ...]
    stream_token_secret: str
    stream_token_ttl_seconds: int
    stream_cookie_name: str
    stream_cookie_secure: bool
    stream_cookie_samesite: str
    runs_events_subject_wildcard: str
    outbox_poll_interval_seconds: float
    outbox_batch_size: int
    outbox_max_attempts: int
    outbox_retry_backoff_base_seconds: float
    outbox_retry_backoff_max_seconds: float
    stripe_webhook_secret: str
    stripe_webhook_tolerance_seconds: int
    artifacts_root_dir: str
    artifact_retention_cleanup_interval_seconds: float
    artifact_retention_cleanup_batch_size: int
    feature_preview_subject: str
    feature_preview_timeout_seconds: float


def _parse_bool(raw: str, *, field_name: str) -> bool:
    text = str(raw or "").strip().lower()
    if text in {"1", "true", "t", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "f", "no", "n", "off"}:
        return False
    raise RuntimeError(f"{field_name} must be true/false")


def load_settings() -> Server1Settings:
    service_root = Path(__file__).resolve().parents[1]
    load_dotenv(service_root / ".env", override=False)
    load_dotenv(Path.cwd() / ".env", override=False)

    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")

    nats_url = os.getenv("NATS_URL", "nats://127.0.0.1:4222").strip()
    dispatch_subject = os.getenv("RUNS_DISPATCH_SUBJECT", "runs.dispatch.v1").strip()
    dispatch_stream = os.getenv("RUNS_DISPATCH_STREAM", "RUNS_DISPATCH").strip()
    events_subject = os.getenv("RUNS_EVENTS_SUBJECT", "runs.events.v1").strip()
    events_subject_prefix = events_subject[:-2] if events_subject.endswith(".>") else events_subject
    events_stream = os.getenv("RUNS_EVENTS_STREAM", "RUNS_EVENTS").strip()
    events_consumer = os.getenv("RUNS_EVENTS_CONSUMER", "server1-runs-events-v1").strip()
    events_queue_group = os.getenv("RUNS_EVENTS_QUEUE_GROUP", "").strip()

    ack_wait_raw = os.getenv("RUNS_EVENTS_ACK_WAIT_SECONDS", "300").strip()
    try:
        runs_events_ack_wait_seconds = float(ack_wait_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_EVENTS_ACK_WAIT_SECONDS must be a number") from exc
    if runs_events_ack_wait_seconds <= 0:
        raise RuntimeError("RUNS_EVENTS_ACK_WAIT_SECONDS must be positive")

    max_deliver_raw = os.getenv("RUNS_EVENTS_MAX_DELIVER", "5").strip()
    try:
        runs_events_max_deliver = int(max_deliver_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_EVENTS_MAX_DELIVER must be an integer") from exc
    if runs_events_max_deliver == 0 or runs_events_max_deliver < -1:
        raise RuntimeError("RUNS_EVENTS_MAX_DELIVER must be -1 or positive")

    max_ack_pending_raw = os.getenv("RUNS_EVENTS_MAX_ACK_PENDING", "8192").strip()
    try:
        runs_events_max_ack_pending = int(max_ack_pending_raw)
    except ValueError as exc:
        raise RuntimeError("RUNS_EVENTS_MAX_ACK_PENDING must be an integer") from exc
    if runs_events_max_ack_pending == 0 or runs_events_max_ack_pending < -1:
        raise RuntimeError("RUNS_EVENTS_MAX_ACK_PENDING must be -1 or positive")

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

    outbox_poll_raw = os.getenv("OUTBOX_POLL_INTERVAL_SECONDS", "1.0").strip()
    try:
        outbox_poll_interval_seconds = float(outbox_poll_raw)
    except ValueError as exc:
        raise RuntimeError("OUTBOX_POLL_INTERVAL_SECONDS must be a number") from exc
    if outbox_poll_interval_seconds <= 0:
        raise RuntimeError("OUTBOX_POLL_INTERVAL_SECONDS must be positive")

    outbox_batch_raw = os.getenv("OUTBOX_BATCH_SIZE", "20").strip()
    try:
        outbox_batch_size = int(outbox_batch_raw)
    except ValueError as exc:
        raise RuntimeError("OUTBOX_BATCH_SIZE must be an integer") from exc
    if outbox_batch_size <= 0:
        raise RuntimeError("OUTBOX_BATCH_SIZE must be positive")

    outbox_attempts_raw = os.getenv("OUTBOX_MAX_ATTEMPTS", "10").strip()
    try:
        outbox_max_attempts = int(outbox_attempts_raw)
    except ValueError as exc:
        raise RuntimeError("OUTBOX_MAX_ATTEMPTS must be an integer") from exc
    if outbox_max_attempts <= 0:
        raise RuntimeError("OUTBOX_MAX_ATTEMPTS must be positive")

    outbox_backoff_base_raw = os.getenv("OUTBOX_RETRY_BACKOFF_BASE_SECONDS", "1.0").strip()
    try:
        outbox_retry_backoff_base_seconds = float(outbox_backoff_base_raw)
    except ValueError as exc:
        raise RuntimeError("OUTBOX_RETRY_BACKOFF_BASE_SECONDS must be a number") from exc
    if outbox_retry_backoff_base_seconds <= 0:
        raise RuntimeError("OUTBOX_RETRY_BACKOFF_BASE_SECONDS must be positive")

    outbox_backoff_max_raw = os.getenv("OUTBOX_RETRY_BACKOFF_MAX_SECONDS", "30.0").strip()
    try:
        outbox_retry_backoff_max_seconds = float(outbox_backoff_max_raw)
    except ValueError as exc:
        raise RuntimeError("OUTBOX_RETRY_BACKOFF_MAX_SECONDS must be a number") from exc
    if outbox_retry_backoff_max_seconds < outbox_retry_backoff_base_seconds:
        raise RuntimeError("OUTBOX_RETRY_BACKOFF_MAX_SECONDS must not be lower than the base value")

    stripe_webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
    stripe_tolerance_raw = os.getenv("STRIPE_WEBHOOK_TOLERANCE_SECONDS", "300").strip()
    try:
        stripe_webhook_tolerance_seconds = int(stripe_tolerance_raw)
    except ValueError as exc:
        raise RuntimeError("STRIPE_WEBHOOK_TOLERANCE_SECONDS must be an integer") from exc
    if stripe_webhook_tolerance_seconds <= 0:
        raise RuntimeError("STRIPE_WEBHOOK_TOLERANCE_SECONDS must be positive")

    default_artifacts_root = (service_root.parents[1] / "artifacts").resolve()
    artifacts_root_dir = os.getenv("ARTIFACTS_ROOT_DIR", str(default_artifacts_root)).strip()
    if not artifacts_root_dir:
        raise RuntimeError("ARTIFACTS_ROOT_DIR must not be empty")

    artifact_cleanup_interval_raw = os.getenv("ARTIFACT_RETENTION_CLEANUP_INTERVAL_SECONDS", "300").strip()
    try:
        artifact_retention_cleanup_interval_seconds = float(artifact_cleanup_interval_raw)
    except ValueError as exc:
        raise RuntimeError("ARTIFACT_RETENTION_CLEANUP_INTERVAL_SECONDS must be a number") from exc
    if artifact_retention_cleanup_interval_seconds <= 0:
        raise RuntimeError("ARTIFACT_RETENTION_CLEANUP_INTERVAL_SECONDS must be positive")

    artifact_cleanup_batch_raw = os.getenv("ARTIFACT_RETENTION_CLEANUP_BATCH_SIZE", "20").strip()
    try:
        artifact_retention_cleanup_batch_size = int(artifact_cleanup_batch_raw)
    except ValueError as exc:
        raise RuntimeError("ARTIFACT_RETENTION_CLEANUP_BATCH_SIZE must be an integer") from exc
    if artifact_retention_cleanup_batch_size <= 0:
        raise RuntimeError("ARTIFACT_RETENTION_CLEANUP_BATCH_SIZE must be positive")

    clerk_jwt_issuer = os.getenv("CLERK_JWT_ISSUER", "").strip()
    if not clerk_jwt_issuer:
        raise RuntimeError("CLERK_JWT_ISSUER is required")

    clerk_jwks_url_raw = os.getenv("CLERK_JWKS_URL", "").strip()
    if clerk_jwks_url_raw:
        clerk_jwks_url = clerk_jwks_url_raw
    else:
        issuer_base = clerk_jwt_issuer.rstrip("/")
        if not issuer_base:
            raise RuntimeError("CLERK_JWT_ISSUER must not be empty")
        clerk_jwks_url = f"{issuer_base}/.well-known/jwks.json"

    clerk_jwt_audience_raw = os.getenv("CLERK_JWT_AUDIENCE", "").strip()
    clerk_jwt_audience = tuple(
        part.strip()
        for part in clerk_jwt_audience_raw.split(",")
        if part.strip()
    )

    clerk_authorized_parties_raw = os.getenv("CLERK_AUTHORIZED_PARTIES", "").strip()
    clerk_authorized_parties = tuple(
        part.strip()
        for part in clerk_authorized_parties_raw.split(",")
        if part.strip()
    )

    stream_token_secret = os.getenv("STREAM_TOKEN_SECRET", "dev-stream-secret-change-me").strip()
    if len(stream_token_secret) < 16:
        raise RuntimeError("STREAM_TOKEN_SECRET must be at least 16 characters long")

    stream_ttl_raw = os.getenv("STREAM_TOKEN_TTL_SECONDS", "60").strip()
    try:
        stream_token_ttl_seconds = int(stream_ttl_raw)
    except ValueError as exc:
        raise RuntimeError("STREAM_TOKEN_TTL_SECONDS must be an integer") from exc
    if stream_token_ttl_seconds <= 0 or stream_token_ttl_seconds > 600:
        raise RuntimeError("STREAM_TOKEN_TTL_SECONDS must be in the range 1..600")

    stream_cookie_name = os.getenv("STREAM_COOKIE_NAME", "subutai_stream").strip()
    if not stream_cookie_name:
        raise RuntimeError("STREAM_COOKIE_NAME must not be empty")

    stream_cookie_secure = _parse_bool(
        os.getenv("STREAM_COOKIE_SECURE", "false").strip(),
        field_name="STREAM_COOKIE_SECURE",
    )

    stream_cookie_samesite = os.getenv("STREAM_COOKIE_SAMESITE", "lax").strip().lower()
    if stream_cookie_samesite not in {"lax", "strict", "none"}:
        raise RuntimeError("STREAM_COOKIE_SAMESITE must be lax/strict/none")
    if stream_cookie_samesite == "none" and not stream_cookie_secure:
        raise RuntimeError("STREAM_COOKIE_SAMESITE=none requires STREAM_COOKIE_SECURE=true")

    feature_preview_subject = os.getenv("FEATURE_PREVIEW_SUBJECT", "feature.preview.request.v1").strip()
    feature_preview_timeout_seconds = float(os.getenv("FEATURE_PREVIEW_TIMEOUT_MS", "3000")) / 1000.0

    return Server1Settings(
        database_url=database_url,
        nats_url=nats_url,
        runs_dispatch_subject=dispatch_subject,
        runs_dispatch_stream=dispatch_stream,
        runs_events_subject=events_subject_prefix,
        runs_events_stream=events_stream,
        runs_events_consumer=events_consumer,
        runs_events_queue_group=events_queue_group,
        runs_events_ack_wait_seconds=runs_events_ack_wait_seconds,
        runs_events_max_deliver=runs_events_max_deliver,
        runs_events_max_ack_pending=runs_events_max_ack_pending,
        nats_stream_max_age_seconds=nats_stream_max_age_seconds,
        nats_duplicate_window_seconds=nats_duplicate_window_seconds,
        clerk_jwks_url=clerk_jwks_url,
        clerk_jwt_issuer=clerk_jwt_issuer,
        clerk_jwt_audience=clerk_jwt_audience,
        clerk_authorized_parties=clerk_authorized_parties,
        stream_token_secret=stream_token_secret,
        stream_token_ttl_seconds=stream_token_ttl_seconds,
        stream_cookie_name=stream_cookie_name,
        stream_cookie_secure=stream_cookie_secure,
        stream_cookie_samesite=stream_cookie_samesite,
        runs_events_subject_wildcard=f"{events_subject_prefix}.>",
        outbox_poll_interval_seconds=outbox_poll_interval_seconds,
        outbox_batch_size=outbox_batch_size,
        outbox_max_attempts=outbox_max_attempts,
        outbox_retry_backoff_base_seconds=outbox_retry_backoff_base_seconds,
        outbox_retry_backoff_max_seconds=outbox_retry_backoff_max_seconds,
        stripe_webhook_secret=stripe_webhook_secret,
        stripe_webhook_tolerance_seconds=stripe_webhook_tolerance_seconds,
        artifacts_root_dir=str(Path(artifacts_root_dir).expanduser().resolve()),
        artifact_retention_cleanup_interval_seconds=artifact_retention_cleanup_interval_seconds,
        artifact_retention_cleanup_batch_size=artifact_retention_cleanup_batch_size,
        feature_preview_subject=feature_preview_subject,
        feature_preview_timeout_seconds=feature_preview_timeout_seconds,
    )
