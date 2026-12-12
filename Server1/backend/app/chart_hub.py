"""ChartHub -- IN-MEMORY distribution hub for live 1s candles (NO database).

The worker hub publishes the 1s candles it builds from aggTrades to the
`live.chart.v1.<user>.<session>` subject (LIVE_CHART, memory storage + short retention).
This ChartHub listens to that subject over CORE NATS (broadcast), keeps a small ring
buffer per session (last ~10 min of candles) and pushes to connected SSE consumers
(asyncio.Queue).

Unlike the existing LiveEventConsumer, it NEVER writes to the DB and has no persistence.
Chart data is ephemeral; history only comes from the ring buffer filled during the session.
"""

import asyncio
import logging
import time
from collections import deque
from typing import Any, Deque, Dict, List, Set, Tuple

from services.shared_contracts.live_contracts import (
    LIVE_CHART_SUBJECT_WILDCARD,
    LiveChartCandleMessage,
)

logger = logging.getLogger("server1.chart_hub")

RING_MAXLEN = 600           # ~10 min of 1s candles (per-session history buffer)
QUEUE_MAXSIZE = 1000        # buffer for slow SSE consumers
IDLE_PRUNE_SECONDS = 300.0  # rings with no subscribers and no candles for this long are dropped
PRUNE_INTERVAL_SECONDS = 120.0


class ChartHub:
    def __init__(self, *, nats_bus) -> None:
        self._nats = nats_bus
        self._rings: Dict[str, Deque[dict]] = {}
        self._ring_last: Dict[str, float] = {}
        self._subs: Dict[str, Set[asyncio.Queue]] = {}
        self._sub = None
        self._prune_task = None

    async def start(self) -> None:
        self._sub = await self._nats.subscribe_core(LIVE_CHART_SUBJECT_WILDCARD, self._on_message)
        self._prune_task = asyncio.create_task(self._prune_loop(), name="chart-hub-prune")
        logger.info("ChartHub listening (core): %s", LIVE_CHART_SUBJECT_WILDCARD)

    async def stop(self) -> None:
        if self._prune_task is not None:
            self._prune_task.cancel()
            try:
                await self._prune_task
            except (asyncio.CancelledError, Exception):
                pass
            self._prune_task = None
        if self._sub is not None:
            try:
                await self._sub.unsubscribe()
            except Exception:
                pass
            self._sub = None

    async def _on_message(self, msg) -> None:
        try:
            candle = LiveChartCandleMessage.model_validate_json(msg.data.decode("utf-8"))
        except Exception:
            return  # malformed messages are skipped silently (the chart is best-effort)
        sid = candle.session_id
        item = {
            "t": candle.t, "o": candle.o, "h": candle.h,
            "l": candle.l, "c": candle.c, "v": candle.v,
        }
        ring = self._rings.get(sid)
        if ring is None:
            ring = deque(maxlen=RING_MAXLEN)
            self._rings[sid] = ring
        ring.append(item)
        self._ring_last[sid] = time.monotonic()
        for q in list(self._subs.get(sid, set())):
            _offer(q, item)

    def subscribe_session(self, session_id: str) -> Tuple[List[dict], asyncio.Queue]:
        """Attach an SSE consumer. Returns (history ring snapshot, live queue)."""
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAXSIZE)
        self._subs.setdefault(session_id, set()).add(q)
        history = list(self._rings.get(session_id, []))
        return history, q

    def history(self, session_id: str, limit: int = RING_MAXLEN) -> List[dict]:
        """In-memory 1s ring snapshot of the session (for the tf=1s chart history endpoint)."""
        ring = self._rings.get(session_id)
        if not ring:
            return []
        items = list(ring)
        return items[-int(limit):] if limit and int(limit) > 0 else items

    def unsubscribe_session(self, session_id: str, q: asyncio.Queue) -> None:
        subs = self._subs.get(session_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._subs.pop(session_id, None)

    async def _prune_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(PRUNE_INTERVAL_SECONDS)
                now = time.monotonic()
                for sid in list(self._rings.keys()):
                    if sid in self._subs:
                        continue  # there is an active viewer
                    last = self._ring_last.get(sid, 0.0)
                    if now - last > IDLE_PRUNE_SECONDS:
                        self._rings.pop(sid, None)
                        self._ring_last.pop(sid, None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("ChartHub prune error: %s", exc)


def _offer(q: asyncio.Queue, item: dict) -> None:
    """If the queue is full, drop the oldest item and add the new one (live chart: fresh > complete)."""
    try:
        q.put_nowait(item)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
            q.put_nowait(item)
        except Exception:
            pass
