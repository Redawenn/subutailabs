"""LiveSessionManager -- live orchestration embedded in the worker.

- Listens to live.control.v1 (JetStream limits): start/stop/pause/resume.
- DB claim/heartbeat (live_sessions). Claiming is an atomic UPDATE (runs._claim_run pattern).
- One LiveSessionSupervisor registered with the SharedLiveDataHub per session.
- Publishes live.events.v1.<user>.<session> events (the backend consumer persists them).
- Startup recovery: orphan sessions left by a restart are stopped on boot (see _recover_on_startup).

Active on a single designated worker (WORKER_LIVE_ENABLED); the hub is a process singleton.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

_SERVER2_ROOT = Path(__file__).resolve().parents[3]
if str(_SERVER2_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVER2_ROOT))

from services.shared_contracts.feature_engine import decompress_compiled_run_config  # noqa: E402
from services.shared_contracts.live_contracts import (  # noqa: E402
    LIVE_CHART_HISTORY_SUBJECT,
    LIVE_CHART_STREAM,
    LIVE_CHART_SUBJECT_WILDCARD,
    LIVE_CONTROL_CONSUMER,
    LIVE_CONTROL_STREAM,
    LIVE_CONTROL_SUBJECT,
    LIVE_EVENTS_STREAM,
    LIVE_EVENTS_SUBJECT_WILDCARD,
    LiveChartCandleMessage,
    LiveChartHistoryRequestMessage,
    LiveChartHistoryResponseMessage,
    LiveControlMessage,
    LiveSessionEventMessage,
    live_chart_subject,
    live_events_subject,
    utc_now_iso,
)

from ..nats_bus import JetStreamConsumerSpec, JetStreamStreamSpec  # noqa: E402
from .shared_live_data_hub import SharedLiveDataHub  # noqa: E402
from .live_session_supervisor import LiveSessionSupervisor  # noqa: E402

logger = logging.getLogger(__name__)

STALE_HEARTBEAT_SECONDS = 90


class LiveSessionManager:
    def __init__(self, *, nats: Any, db_pool: Any, worker_id: str, workspace_dir: str = "") -> None:
        self._nats = nats
        self._db = db_pool
        self._worker_id = str(worker_id)
        self._workspace_dir = str(workspace_dir or "")
        self._hub = SharedLiveDataHub()
        self._supervisors: Dict[str, LiveSessionSupervisor] = {}
        self._seq: Dict[str, int] = {}
        self._sub = None
        self._chart_history_sub = None  # chart history klines request/reply subscription
        self._boot_at = None  # DB-clock boot time of this worker instance (orphan detection)
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        await self._nats.ensure_streams([
            JetStreamStreamSpec(name=LIVE_CONTROL_STREAM, subject=LIVE_CONTROL_SUBJECT, retention="limits"),
            JetStreamStreamSpec(name=LIVE_EVENTS_STREAM, subject=LIVE_EVENTS_SUBJECT_WILDCARD, retention="limits"),
            # Chart: not persisted -> memory storage + short max_age (no bloat, no DB).
            # duplicate_window must be SMALLER than max_age (NATS rule); dedup is not critical anyway.
            JetStreamStreamSpec(
                name=LIVE_CHART_STREAM, subject=LIVE_CHART_SUBJECT_WILDCARD,
                retention="limits", storage="memory", max_age_seconds=60.0,
                duplicate_window_seconds=10.0,
            ),
        ])
        await self._hub.start()
        # Take the boot time from the DB clock; orphan detection (heartbeat < boot) relies on it.
        self._boot_at = await self._db_now()
        # Clean up orphans BEFORE listening to control (so they do not collide with a redelivered start).
        await self._recover_on_startup()
        self._sub = await self._nats.subscribe(
            consumer=JetStreamConsumerSpec(
                subject=LIVE_CONTROL_SUBJECT,
                stream_name=LIVE_CONTROL_STREAM,
                durable_name=LIVE_CONTROL_CONSUMER,
                queue_group=None,  # single live worker; each command goes to a single consumer
            ),
            callback=self._on_control,
        )
        # Chart HISTORY klines request/reply (core NATS; preview pattern). The backend sends the request,
        # and the worker answers with the SAME hub.feed.fetch_klines used by warmup.
        self._chart_history_sub = await self._nats.subscribe_core(
            LIVE_CHART_HISTORY_SUBJECT,
            queue="live_chart_history",
            callback=self._on_chart_history_request,
        )
        logger.info("LiveSessionManager ready - worker_id=%s", self._worker_id)

    async def _db_now(self):
        async with self._db.acquire() as conn:
            return await conn.fetchval("SELECT NOW()")

    async def stop(self) -> None:
        if self._sub is not None:
            try:
                await self._sub.unsubscribe()
            except Exception:
                pass
            self._sub = None
        if self._chart_history_sub is not None:
            try:
                await self._chart_history_sub.unsubscribe()
            except Exception:
                pass
            self._chart_history_sub = None
        for sid in list(self._supervisors.keys()):
            try:
                await self._supervisors[sid].stop()
            except Exception:
                pass
        self._supervisors.clear()
        await self._hub.stop()

    # -- control messages ------------------------------------------------

    async def _on_control(self, msg) -> None:
        try:
            ctrl = LiveControlMessage.model_validate_json(msg.data.decode("utf-8"))
        except Exception as exc:
            logger.error("Live control parse error: %s", exc)
            await _ack(msg)
            return
        try:
            if ctrl.action == "start":
                await self._handle_start(ctrl.session_id, ctrl.user_id)
            elif ctrl.action == "stop":
                await self._handle_stop(ctrl.session_id, reason="manual")
            elif ctrl.action in ("pause", "resume"):
                await self._handle_pause(ctrl.session_id, paused=(ctrl.action == "pause"))
        except Exception as exc:
            logger.exception("Live control processing error (%s): %s", ctrl.action, exc)
            await self._mark_error(ctrl.session_id, str(exc))
        finally:
            await _ack(msg)

    async def _handle_start(self, session_id: str, user_id: str) -> None:
        async with self._lock:
            if session_id in self._supervisors:
                return  # already running (idempotent)
        row = await self._claim(session_id)
        if row is None:
            logger.warning("Session could not be claimed (another worker or invalid state): %s", session_id)
            return
        await self._launch_supervisor(session_id, user_id, row)

    async def _launch_supervisor(self, session_id: str, user_id: str, row: Dict[str, Any]) -> None:
        raw = row.get("compiled_live_config")
        encoding = row.get("compiled_encoding") or "zstd"
        if raw is None:
            raise ValueError("compiled_live_config is empty")
        live_config = decompress_compiled_run_config(bytes(raw), encoding=str(encoding))
        self._seq[session_id] = int(row.get("last_event_sequence") or 0)
        max_duration = row.get("max_duration_seconds")
        started_at = row.get("started_at")
        started_at_ms = int(started_at.timestamp() * 1000) if started_at is not None else None
        source_run_id = row.get("source_run_id")

        sup = LiveSessionSupervisor(
            session_id=session_id, user_id=user_id, live_config=live_config, hub=self._hub,
            emit_event=self._make_emitter(session_id, user_id),
            emit_chart=self._make_chart_emitter(session_id, user_id),
            heartbeat=self._make_heartbeat(session_id),
            workspace_dir=self._workspace_dir,
            max_duration_seconds=(int(max_duration) if max_duration else None),
            session_started_at_ms=started_at_ms,
            source_run_id=(str(source_run_id) if source_run_id is not None else None),
            on_auto_stop=self._make_auto_stop(session_id, user_id),
        )
        async with self._lock:
            self._supervisors[session_id] = sup
        try:
            await sup.start()
        except Exception:
            async with self._lock:
                self._supervisors.pop(session_id, None)
            raise

    async def _handle_stop(self, session_id: str, *, reason: str = "manual") -> None:
        async with self._lock:
            sup = self._supervisors.pop(session_id, None)
        finalize_payload = None
        user_id = None
        if sup is not None:
            user_id = sup.user_id
            try:
                # First produce the FULL metrics + artifacts (the broker is still configured)...
                finalize_payload = await sup.finalize(stop_reason=reason)
            except Exception as exc:
                logger.warning("Live finalize error (%s): %s", session_id, exc)
            # ...persist the results BEFORE the 'stopped' event (so the frontend sees them on its final refetch).
            if finalize_payload is not None and user_id is not None:
                await self._persist_results(session_id, user_id, reason, finalize_payload)
            try:
                await sup.stop()
            except Exception as exc:
                logger.warning("Live supervisor stop error (%s): %s", session_id, exc)
        await self._set_status(session_id, "stopped", stopped=True, stop_reason=reason)

    def _make_auto_stop(self, session_id: str, user_id: str):
        async def _auto_stop(reason: str) -> None:
            # The watchdog runs in its own task; run stop in a separate task (so it does not wait on its own teardown).
            asyncio.create_task(
                self._handle_stop(session_id, reason=reason),
                name=f"live-autostop-{session_id}",
            )
        return _auto_stop

    async def _persist_results(
        self, session_id: str, user_id: str, reason: str, payload: Dict[str, Any]
    ) -> None:
        """Writes the final performance summary + artifact paths to live_session_results."""
        import json as _json

        head = dict(payload.get("headline") or {})
        paths = dict(payload.get("paths") or {})
        summary = dict(payload.get("summary") or {})
        equity_curve = dict(payload.get("equity_curve") or {})
        duration_seconds = int(summary.get("duration_seconds") or 0)
        try:
            async with self._db.acquire() as conn:
                async with conn.transaction():
                    await conn.execute(
                        """
                        INSERT INTO live_session_results
                            (session_id, user_id, duration_seconds, stop_reason, trade_count,
                             win_rate_pct, avg_net_bps, cumulative_net_bps, net_pnl_quote,
                             gross_pnl_quote, sharpe, sortino, calmar, profit_factor,
                             max_drawdown_bps, max_drawdown_quote, final_equity, total_return_pct,
                             artifact_root_path, paperbroker_dir, results_dir, live_summary_path,
                             equity_curve_path, trades_path, wallet_timeline_path,
                             summary_json, equity_curve_json)
                        VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13,
                                $14, $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25,
                                $26::jsonb, $27::jsonb)
                        ON CONFLICT (session_id) DO UPDATE SET
                            duration_seconds = EXCLUDED.duration_seconds,
                            stop_reason = EXCLUDED.stop_reason,
                            trade_count = EXCLUDED.trade_count,
                            win_rate_pct = EXCLUDED.win_rate_pct,
                            avg_net_bps = EXCLUDED.avg_net_bps,
                            cumulative_net_bps = EXCLUDED.cumulative_net_bps,
                            net_pnl_quote = EXCLUDED.net_pnl_quote,
                            gross_pnl_quote = EXCLUDED.gross_pnl_quote,
                            sharpe = EXCLUDED.sharpe, sortino = EXCLUDED.sortino,
                            calmar = EXCLUDED.calmar, profit_factor = EXCLUDED.profit_factor,
                            max_drawdown_bps = EXCLUDED.max_drawdown_bps,
                            max_drawdown_quote = EXCLUDED.max_drawdown_quote,
                            final_equity = EXCLUDED.final_equity,
                            total_return_pct = EXCLUDED.total_return_pct,
                            artifact_root_path = EXCLUDED.artifact_root_path,
                            paperbroker_dir = EXCLUDED.paperbroker_dir,
                            results_dir = EXCLUDED.results_dir,
                            live_summary_path = EXCLUDED.live_summary_path,
                            equity_curve_path = EXCLUDED.equity_curve_path,
                            trades_path = EXCLUDED.trades_path,
                            wallet_timeline_path = EXCLUDED.wallet_timeline_path,
                            summary_json = EXCLUDED.summary_json,
                            equity_curve_json = EXCLUDED.equity_curve_json,
                            updated_at = NOW()
                        """,
                        session_id, user_id, duration_seconds, reason,
                        int(head.get("trade_count") or 0),
                        head.get("win_rate_pct"), head.get("avg_net_bps"),
                        head.get("cumulative_net_bps"), head.get("net_pnl_quote"),
                        head.get("gross_pnl_quote"), head.get("sharpe"), head.get("sortino"),
                        head.get("calmar"), head.get("profit_factor"),
                        head.get("max_drawdown_bps"), head.get("max_drawdown_quote"),
                        head.get("final_equity"), head.get("total_return_pct"),
                        paths.get("artifact_root_path"), paths.get("paperbroker_dir"),
                        paths.get("results_dir"), paths.get("live_summary_path"),
                        paths.get("equity_curve_path"), paths.get("trades_path"),
                        paths.get("wallet_timeline_path"),
                        _json.dumps(summary, ensure_ascii=False, default=str),
                        _json.dumps(equity_curve, ensure_ascii=False, default=str),
                    )
                    await conn.execute(
                        """
                        UPDATE live_sessions
                           SET artifact_root_path = $2, stop_reason = $3, updated_at = NOW()
                         WHERE id = $1
                        """,
                        session_id, paths.get("artifact_root_path"), reason,
                    )
        except Exception as exc:
            logger.warning("Live results persist error (%s): %s", session_id, exc)

    async def _handle_pause(self, session_id: str, *, paused: bool) -> None:
        async with self._lock:
            sup = self._supervisors.get(session_id)
        if sup is not None:
            await sup.set_paused(paused)
        await self._set_status(session_id, "live_paused" if paused else "live_running")

    # -- DB ------------------------------------------------------------

    async def _claim(self, session_id: str) -> Optional[Dict[str, Any]]:
        async with self._db.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE live_sessions
                   SET status = 'live_running',
                       worker_id = $2,
                       last_heartbeat_at = NOW(),
                       started_at = COALESCE(started_at, NOW()),
                       updated_at = NOW()
                 WHERE id = $1
                   AND (
                        status IN ('starting', 'error')
                     OR (status IN ('live_running','live_paused')
                         AND (worker_id IS NULL OR last_heartbeat_at < NOW() - ($3 || ' seconds')::interval))
                   )
                RETURNING id, user_id, source_run_id, compiled_live_config, compiled_encoding,
                          last_event_sequence, max_duration_seconds, started_at
                """,
                session_id, self._worker_id, str(STALE_HEARTBEAT_SECONDS),
            )
            return dict(row) if row is not None else None

    async def _set_status(
        self, session_id: str, status: str, *, stopped: bool = False, stop_reason: Optional[str] = None
    ) -> None:
        async with self._db.acquire() as conn:
            await conn.execute(
                """
                UPDATE live_sessions
                   SET status = $2,
                       stopped_at = CASE WHEN $3 THEN NOW() ELSE stopped_at END,
                       stop_reason = COALESCE($4, stop_reason),
                       updated_at = NOW()
                 WHERE id = $1
                """,
                session_id, status, bool(stopped), stop_reason,
            )

    async def _mark_error(self, session_id: str, message: str) -> None:
        try:
            async with self._db.acquire() as conn:
                await conn.execute(
                    "UPDATE live_sessions SET status='error', error_message=$2, updated_at=NOW() WHERE id=$1",
                    session_id, str(message)[:2000],
                )
        except Exception:
            pass

    async def _recover_on_startup(self) -> None:
        """Automatically STOPS orphan live sessions after a system reset (worker/backend/NATS
        restart) instead of resuming them (the old behavior).

        Logic: this worker instance booted at boot_at. A session that was RUNNING before has a
        last_heartbeat_at earlier than boot_at (its heartbeat stopped on the crash) -> orphan -> stop.
        Sessions started by this worker after boot have heartbeats after boot -> unaffected.
        'starting' sessions with a NULL heartbeat (never ran) are NOT TOUCHED -> the control
        message starts them normally (a legitimate session is not killed).

        Resuming made no sense because the in-memory broker state is lost on restart; a clean
        stop (stop_reason='system_restart') is the correct behavior. No performance summary is
        produced (no broker state); the session is only marked as 'stopped'."""
        if self._boot_at is None:
            return
        try:
            async with self._db.acquire() as conn:
                rows = await conn.fetch(
                    """
                    UPDATE live_sessions
                       SET status='stopped', stopped_at=NOW(),
                           stop_reason='system_restart', updated_at=NOW()
                     WHERE status IN ('live_running','live_paused','starting')
                       AND last_heartbeat_at IS NOT NULL
                       AND last_heartbeat_at < $1
                    RETURNING id
                    """,
                    self._boot_at,
                )
            if rows:
                logger.info(
                    "Automatically stopped %d orphan live session(s) after a system restart (system_restart)",
                    len(rows),
                )
        except Exception as exc:
            logger.warning("Live startup orphan-stop error: %s", exc)

    # -- event publishing --------------------------------------------------

    def _make_emitter(self, session_id: str, user_id: str):
        async def _emit(*, type: str, status: str, message: str = "", payload: Optional[Dict[str, Any]] = None) -> None:
            seq = self._seq.get(session_id, 0) + 1
            self._seq[session_id] = seq
            event = LiveSessionEventMessage(
                event_id=str(uuid.uuid4()), session_id=session_id, user_id=user_id,
                event_sequence=seq, status=status, type=type, message=message,
                timestamp=utc_now_iso(), payload=dict(payload or {}),
            )
            subject = live_events_subject(user_id, session_id)
            try:
                await self._nats.publish_json(
                    subject=subject, payload=event.model_dump(mode="python"),
                    msg_id=event.event_id, stream=LIVE_EVENTS_STREAM,
                )
            except Exception as exc:
                logger.warning("Live event publish failed (%s): %s", session_id, exc)
            # Reflect the status and sequence in live_sessions (for the API).
            try:
                async with self._db.acquire() as conn:
                    await conn.execute(
                        "UPDATE live_sessions SET status=$2, last_event_sequence=$3, updated_at=NOW() WHERE id=$1",
                        session_id, status, seq,
                    )
            except Exception:
                pass
        return _emit

    def _make_chart_emitter(self, session_id: str, user_id: str):
        """Publishes a 1s chart candle to the LIVE_CHART channel (no DB; best-effort, short retention)."""
        subject = live_chart_subject(user_id, session_id)

        async def _emit_chart(candle: Dict[str, Any]) -> None:
            try:
                msg = LiveChartCandleMessage(
                    session_id=session_id, user_id=user_id,
                    t=int(candle["t"]), o=float(candle["o"]), h=float(candle["h"]),
                    l=float(candle["l"]), c=float(candle["c"]),
                    v=float(candle.get("v", 0.0)), closed=bool(candle.get("closed", True)),
                )
                await self._nats.publish_json(
                    subject=subject, payload=msg.model_dump(mode="python"),
                    msg_id=f"{session_id}-{msg.t}", stream=LIVE_CHART_STREAM,
                )
            except Exception as exc:
                logger.debug("Chart candle publish skipped (%s): %s", session_id, exc)

        return _emit_chart

    # -- chart history klines request/reply ------------------------------

    async def _on_chart_history_request(self, msg) -> None:
        """Core NATS request/reply: answers the backend's chart history klines request."""
        reply = getattr(msg, "reply", "")
        if not reply:
            return
        resp = await self._build_chart_history_response(msg.data)
        try:
            await msg.respond(resp)
        except Exception as exc:
            logger.warning("Could not send the chart history reply: %s", exc)

    async def _build_chart_history_response(self, raw: bytes) -> bytes:
        """Fetches Binance klines with the SAME hub.feed.fetch_klines used by warmup and maps
        them to {t,o,h,l,c,v} candles. Errors never leak; it always returns a valid reply."""
        request_id = ""
        try:
            req = LiveChartHistoryRequestMessage.model_validate_json(raw.decode("utf-8"))
            request_id = req.request_id
        except Exception as exc:
            return LiveChartHistoryResponseMessage(
                request_id=request_id, ok=False, error=f"invalid request: {exc}"
            ).model_dump_json().encode("utf-8")
        try:
            if req.interval == "1s":
                # Futures has NO 1s klines -> fetch the latest aggTrades and reduce them into 1s
                # buckets EXACTLY like the live builder (parity). One request (<=1000 aggTrades) usually covers minutes.
                rows = await self._hub.feed.fetch_agg_trades(symbol=req.symbol, limit=1000)
                candles = _aggtrades_to_1s_candles(rows, int(req.limit))
            else:
                rows = await self._hub.feed.fetch_klines(
                    symbol=req.symbol, interval=req.interval, limit=int(req.limit)
                )
                candles = [
                    {"t": int(k[0]), "o": float(k[1]), "h": float(k[2]),
                     "l": float(k[3]), "c": float(k[4]), "v": float(k[5])}
                    for k in rows if isinstance(k, (list, tuple)) and len(k) >= 6
                ]
            return LiveChartHistoryResponseMessage(
                request_id=request_id, ok=True, candles=candles
            ).model_dump_json().encode("utf-8")
        except Exception as exc:
            return LiveChartHistoryResponseMessage(
                request_id=request_id, ok=False, error=f"could not fetch history: {exc}"
            ).model_dump_json().encode("utf-8")

    def _make_heartbeat(self, session_id: str):
        async def _hb() -> None:
            async with self._db.acquire() as conn:
                await conn.execute(
                    "UPDATE live_sessions SET last_heartbeat_at=NOW(), updated_at=NOW() WHERE id=$1",
                    session_id,
                )
        return _hb


def _aggtrades_to_1s_candles(rows, limit: int) -> list:
    """Reduces a REST aggTrade list (ascending time) into 1s OHLCV candles.
    IDENTICAL to the live hub's `_accumulate_chart_tick` logic: second bucket [o,h,l,c,v],
    o=first price in the second, c=last price, v=Sigma(q). Returns the last `limit` seconds."""
    buckets: dict = {}  # sec_ms -> [o, h, l, c, v]
    for r in rows:
        if not isinstance(r, dict):
            continue
        try:
            t = int(r["T"])
            price = float(r["p"])
            qty = float(r["q"])
        except (KeyError, TypeError, ValueError):
            continue
        if t <= 0 or price <= 0:
            continue
        sec = (t // 1000) * 1000
        b = buckets.get(sec)
        if b is None:
            buckets[sec] = [price, price, price, price, qty]
        else:
            if price > b[1]:
                b[1] = price
            if price < b[2]:
                b[2] = price
            b[3] = price
            b[4] += qty
    secs = sorted(buckets.keys())
    if limit and limit > 0:
        secs = secs[-int(limit):]
    return [
        {"t": s, "o": buckets[s][0], "h": buckets[s][1], "l": buckets[s][2],
         "c": buckets[s][3], "v": buckets[s][4]}
        for s in secs
    ]


async def _ack(msg) -> None:
    try:
        await msg.ack()
    except Exception:
        pass
