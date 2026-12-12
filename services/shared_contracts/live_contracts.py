"""Live (forward paper-trading) cross-plane contracts.

- LiveControlMessage  : Server1 -> Server2, subject `live.control.v1`
  (start/stop/pause/resume). NOT a work queue; JetStream limits + DB claim.
- LiveSessionEventMessage : Server2 -> Server1, subject
  `live.events.v1.<user_id>.<session_id>` (bar/decision/trade/equity/status).

Same style as run_contracts.py; live events are more varied, so they carry a
flexible `payload` dict instead of a rigid artifact model.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field


LIVE_SESSION_STATES = (
    "starting",
    "live_running",
    "live_paused",
    "stopping",
    "stopped",
    "error",
)
LiveSessionState = Literal[
    "starting",
    "live_running",
    "live_paused",
    "stopping",
    "stopped",
    "error",
]

LIVE_CONTROL_ACTIONS = ("start", "stop", "pause", "resume")
LiveControlAction = Literal["start", "stop", "pause", "resume"]

# NATS subject / stream constants (shared by the Server1 backend and the Server2 worker).
LIVE_CONTROL_SUBJECT = "live.control.v1"
LIVE_CONTROL_STREAM = "LIVE_CONTROL"
LIVE_CONTROL_CONSUMER = "live_control_consumer"
LIVE_EVENTS_SUBJECT_PREFIX = "live.events.v1"
LIVE_EVENTS_SUBJECT_WILDCARD = "live.events.v1.>"
LIVE_EVENTS_STREAM = "LIVE_EVENTS"
LIVE_EVENTS_CONSUMER = "live_events_consumer"
LIVE_EVENTS_QUEUE_GROUP = "live_events_consumer"

# Chart: live 1s candle stream (Server2 -> Server1). NOT PERSISTED: memory stream +
# short max_age, never written to the DB. Fully separate from the model/broker LIVE_EVENTS path.
LIVE_CHART_SUBJECT_PREFIX = "live.chart.v1"
LIVE_CHART_SUBJECT_WILDCARD = "live.chart.v1.>"
LIVE_CHART_STREAM = "LIVE_CHART"
LIVE_CHART_CONSUMER = "live_chart_consumer"


def live_events_subject(user_id: str, session_id: str) -> str:
    return f"{LIVE_EVENTS_SUBJECT_PREFIX}.{user_id}.{session_id}"


def live_chart_subject(user_id: str, session_id: str) -> str:
    return f"{LIVE_CHART_SUBJECT_PREFIX}.{user_id}.{session_id}"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LiveControlMessage(BaseModel):
    """Server1 -> Server2 control command (start/stop/pause/resume)."""

    version: str = "v1"
    control_id: str
    action: LiveControlAction
    session_id: str
    user_id: str
    created_at: str = Field(default_factory=utc_now_iso)


class LiveSessionEventMessage(BaseModel):
    """Server2 -> Server1 live event (status/bar/decision/trade/equity).

    `type` examples: session_started, warmup_completed, bar_processed,
    decision, trade_opened, trade_closed, position_snapshot, equity_snapshot,
    heartbeat, paused, resumed, stopped, error.
    `payload`: type-specific data (trade row, equity point, performance metrics...).
    """

    version: str = "v1"
    event_id: str
    session_id: str
    user_id: str
    event_sequence: int = Field(ge=1)
    status: LiveSessionState
    type: str = Field(min_length=1)
    message: str = Field(default="")
    timestamp: str = Field(default_factory=utc_now_iso)
    payload: Dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None


class LiveChartCandleMessage(BaseModel):
    """Server2 -> Server1 single 1s candle (for the chart). Not persisted; built in the hub
    from aggTrade ticks. `t` = candle open (second start) in ms; o/h/l/c prices, v volume."""

    version: str = "v1"
    session_id: str
    user_id: str
    t: int  # bar_open_ms (second-aligned)
    o: float
    h: float
    l: float
    c: float
    v: float = 0.0
    closed: bool = True


# Chart HISTORY (REST klines) - core NATS request/reply. Backend (request) -> worker (reply).
# The worker calls the SAME hub.feed.fetch_klines used by warmup; no HTTP client is added to
# the backend (feature_preview request/reply pattern). tf=1s never reaches the worker (the backend serves it from its buffer).
LIVE_CHART_HISTORY_SUBJECT = "live.chart.history.request.v1"


class LiveChartHistoryRequestMessage(BaseModel):
    version: str = "v1"
    request_id: str
    symbol: str
    interval: str  # 1s (aggTrades->1s bar) or a Binance kline interval: 1m/5m/15m/30m/1h/4h
    limit: int = 300


class LiveChartHistoryResponseMessage(BaseModel):
    version: str = "v1"
    request_id: str
    ok: bool
    candles: list = Field(default_factory=list)  # [{t,o,h,l,c,v}]
    error: Optional[str] = None
