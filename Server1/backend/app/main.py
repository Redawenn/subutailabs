import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware

from .artifact_retention import ArtifactRetentionCleaner
from .config import load_settings
from .database import create_db_pool, ping_db
from .event_consumer import WorkerEventConsumer
from .event_consumer_live import LiveEventConsumer
from .chart_hub import ChartHub
from services.shared_contracts.live_contracts import (
    LIVE_CHART_STREAM,
    LIVE_CHART_SUBJECT_WILDCARD,
    LIVE_CONTROL_STREAM,
    LIVE_CONTROL_SUBJECT,
    LIVE_EVENTS_CONSUMER,
    LIVE_EVENTS_QUEUE_GROUP,
    LIVE_EVENTS_STREAM,
    LIVE_EVENTS_SUBJECT_WILDCARD,
)
from .nats_bus import JetStreamStreamSpec, NatsBus
from .outbox_publisher import DispatchOutboxPublisher
from .rate_limit import InMemorySlidingWindowRateLimiter
from .routes import (
    admin,
    auth,
    datasets,
    entitlements,
    feature_sets,
    label_sets,
    live_sessions,
    models_catalog,
    notifications,
    overview,
    plans,
    runs,
    search,
    strategies,
    stripe,
)


logger = logging.getLogger("server1")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")

# Some settings such as CORS are read with os.getenv at import time (in add_middleware below).
# load_settings() only runs at startup, so .env is loaded here, BEFORE add_middleware.
# Otherwise CORS_ALLOW_ORIGINS would never be read from .env and the hardcoded default would remain.
_service_root = Path(__file__).resolve().parents[1]
load_dotenv(_service_root / ".env", override=False)
load_dotenv(Path.cwd() / ".env", override=False)

app = FastAPI(
    title="Subutai Server 1",
    version="0.1.0",
    description="FastAPI backend + orchestrator skeleton",
)


def _resolve_cors_origins() -> list[str]:
    raw = os.getenv(
        "CORS_ALLOW_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
    origins = [part.strip() for part in raw.split(",") if part.strip()]
    if not origins:
        return ["http://localhost:3000", "http://127.0.0.1:3000"]
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_resolve_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(datasets.router)
app.include_router(feature_sets.router)
app.include_router(label_sets.router)
app.include_router(models_catalog.router)
app.include_router(overview.router)
app.include_router(search.router)
app.include_router(strategies.router)
app.include_router(notifications.router)
app.include_router(entitlements.router)
app.include_router(admin.router)
app.include_router(plans.router)
app.include_router(stripe.router)
app.include_router(runs.router)
app.include_router(live_sessions.router)


@app.on_event("startup")
async def on_startup():
    settings = load_settings()
    db_pool = await create_db_pool(settings.database_url)
    # Single source for schema management: db/schema.sql (applied manually with
    # reset_schema.py + apply_schema.py). The backend does NOT run DDL on startup.
    nats_bus = NatsBus(settings.nats_url, client_name="subutai-server1")
    await nats_bus.connect()
    await nats_bus.ensure_streams(
        [
            JetStreamStreamSpec(
                name=settings.runs_dispatch_stream,
                subject=settings.runs_dispatch_subject,
                retention="workqueue",
                max_age_seconds=settings.nats_stream_max_age_seconds,
                duplicate_window_seconds=settings.nats_duplicate_window_seconds,
            ),
            JetStreamStreamSpec(
                name=settings.runs_events_stream,
                subject=settings.runs_events_subject_wildcard,
                retention="limits",
                max_age_seconds=settings.nats_stream_max_age_seconds,
                duplicate_window_seconds=settings.nats_duplicate_window_seconds,
            ),
            # Live (forward) control + event streams (NOT a work queue).
            JetStreamStreamSpec(
                name=LIVE_CONTROL_STREAM,
                subject=LIVE_CONTROL_SUBJECT,
                retention="limits",
                max_age_seconds=settings.nats_stream_max_age_seconds,
                duplicate_window_seconds=settings.nats_duplicate_window_seconds,
            ),
            JetStreamStreamSpec(
                name=LIVE_EVENTS_STREAM,
                subject=LIVE_EVENTS_SUBJECT_WILDCARD,
                retention="limits",
                max_age_seconds=settings.nats_stream_max_age_seconds,
                duplicate_window_seconds=settings.nats_duplicate_window_seconds,
            ),
            # 1s chart candles: not persisted -> memory storage + short max_age (no DB, no bloat).
            # duplicate_window must be SMALLER than max_age (NATS rule).
            JetStreamStreamSpec(
                name=LIVE_CHART_STREAM,
                subject=LIVE_CHART_SUBJECT_WILDCARD,
                retention="limits",
                storage="memory",
                max_age_seconds=60.0,
                duplicate_window_seconds=10.0,
            ),
        ]
    )

    event_consumer = WorkerEventConsumer(
        pool=db_pool,
        nats_bus=nats_bus,
        subject=settings.runs_events_subject_wildcard,
        stream_name=settings.runs_events_stream,
        durable_name=settings.runs_events_consumer,
        queue_group=settings.runs_events_queue_group,
        ack_wait_seconds=settings.runs_events_ack_wait_seconds,
        max_deliver=settings.runs_events_max_deliver,
        max_ack_pending=settings.runs_events_max_ack_pending,
    )
    await event_consumer.start()

    live_event_consumer = LiveEventConsumer(
        pool=db_pool,
        nats_bus=nats_bus,
        subject=LIVE_EVENTS_SUBJECT_WILDCARD,
        stream_name=LIVE_EVENTS_STREAM,
        durable_name=LIVE_EVENTS_CONSUMER,
        queue_group=LIVE_EVENTS_QUEUE_GROUP,
        ack_wait_seconds=settings.runs_events_ack_wait_seconds,
        max_deliver=settings.runs_events_max_deliver,
        max_ack_pending=settings.runs_events_max_ack_pending,
    )
    await live_event_consumer.start()

    chart_hub = ChartHub(nats_bus=nats_bus)
    await chart_hub.start()

    outbox_publisher = DispatchOutboxPublisher(
        pool=db_pool,
        nats_bus=nats_bus,
        dispatch_subject=settings.runs_dispatch_subject,
        dispatch_stream=settings.runs_dispatch_stream,
        poll_interval_seconds=settings.outbox_poll_interval_seconds,
        batch_size=settings.outbox_batch_size,
        max_attempts=settings.outbox_max_attempts,
        retry_backoff_base_seconds=settings.outbox_retry_backoff_base_seconds,
        retry_backoff_max_seconds=settings.outbox_retry_backoff_max_seconds,
    )
    await outbox_publisher.start()

    artifact_retention_cleaner = ArtifactRetentionCleaner(
        pool=db_pool,
        artifacts_root_dir=settings.artifacts_root_dir,
        poll_interval_seconds=settings.artifact_retention_cleanup_interval_seconds,
        batch_size=settings.artifact_retention_cleanup_batch_size,
    )
    await artifact_retention_cleaner.start()
    rate_limiter = InMemorySlidingWindowRateLimiter(max_entries=50000)

    app.state.settings = settings
    app.state.db_pool = db_pool
    app.state.nats_bus = nats_bus
    app.state.event_consumer = event_consumer
    app.state.live_event_consumer = live_event_consumer
    app.state.chart_hub = chart_hub
    app.state.outbox_publisher = outbox_publisher
    app.state.artifact_retention_cleaner = artifact_retention_cleaner
    app.state.rate_limiter = rate_limiter

    logger.info("Server1 startup completed")


@app.on_event("shutdown")
async def on_shutdown():
    artifact_retention_cleaner = getattr(app.state, "artifact_retention_cleaner", None)
    if artifact_retention_cleaner is not None:
        await artifact_retention_cleaner.stop()

    outbox_publisher = getattr(app.state, "outbox_publisher", None)
    if outbox_publisher is not None:
        await outbox_publisher.stop()

    event_consumer = getattr(app.state, "event_consumer", None)
    if event_consumer is not None:
        await event_consumer.stop()

    live_event_consumer = getattr(app.state, "live_event_consumer", None)
    if live_event_consumer is not None:
        await live_event_consumer.stop()

    chart_hub = getattr(app.state, "chart_hub", None)
    if chart_hub is not None:
        await chart_hub.stop()

    nats_bus = getattr(app.state, "nats_bus", None)
    if nats_bus is not None:
        await nats_bus.close()

    db_pool = getattr(app.state, "db_pool", None)
    if db_pool is not None:
        await db_pool.close()

    logger.info("Server1 shutdown completed")


@app.get("/api/v1/health")
async def health(request: Request):
    db_pool = getattr(request.app.state, "db_pool", None)
    nats_bus = getattr(request.app.state, "nats_bus", None)
    db_ok = await ping_db(db_pool) if db_pool is not None else False
    nats_ok = bool(nats_bus is not None and nats_bus.is_connected)
    return {"status": "ok" if (db_ok and nats_ok) else "degraded", "db": db_ok, "nats": nats_ok}


@app.get("/")
async def root():
    return {"service": "server1", "message": "Subutai orchestrator API"}
