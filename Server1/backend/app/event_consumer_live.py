"""LiveEventConsumer -- listens to live.events.v1.> and persists to the DB.

Live counterpart of WorkerEventConsumer, but simpler: no artifacts, no usage accounting.
- live_session_events: timeline (idempotent event_id + sequence guard).
- live_session_trade_rows: upserts the payload of type == "trade_closed".

Session STATE is written to live_sessions by the LiveSessionManager (worker); this
consumer only keeps the timeline and trade records.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import asyncpg

from services.shared_contracts.live_contracts import LiveSessionEventMessage

from .nats_bus import JetStreamConsumerSpec

logger = logging.getLogger("server1.live_events")


class LiveEventConsumer:
    def __init__(
        self,
        *,
        pool: asyncpg.Pool,
        nats_bus,
        subject: str,
        stream_name: str,
        durable_name: str,
        queue_group: Optional[str],
        ack_wait_seconds: float = 30.0,
        max_deliver: int = -1,
        max_ack_pending: int = 1024,
    ):
        self._pool = pool
        self._nats_bus = nats_bus
        self._subject = subject
        self._stream_name = stream_name
        self._durable_name = durable_name
        self._queue_group = (queue_group or "").strip() or None
        self._ack_wait_seconds = ack_wait_seconds
        self._max_deliver = max_deliver
        self._max_ack_pending = max_ack_pending
        self._subscription = None

    async def start(self):
        self._subscription = await self._nats_bus.subscribe(
            consumer=JetStreamConsumerSpec(
                subject=self._subject,
                stream_name=self._stream_name,
                durable_name=self._durable_name,
                queue_group=self._queue_group,
                ack_wait_seconds=self._ack_wait_seconds,
                max_deliver=self._max_deliver,
                max_ack_pending=self._max_ack_pending,
            ),
            callback=self._on_message,
        )
        logger.info("Listening to live events: subject=%s, stream=%s", self._subject, self._stream_name)

    async def stop(self):
        if self._subscription is not None:
            await self._subscription.unsubscribe()
            self._subscription = None

    async def _on_message(self, msg):
        try:
            event = LiveSessionEventMessage.model_validate_json(msg.data.decode("utf-8"))
        except Exception as exc:
            logger.error("Live event parse error: %s", exc)
            await _ack(msg)
            return
        try:
            await self._apply(event)
        except Exception as exc:
            logger.exception("Live event DB apply error: %s", exc)
            await _nak(msg)
            return
        await _ack(msg)

    async def _apply(self, event: LiveSessionEventMessage):
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                sess = await conn.fetchrow(
                    "SELECT id, user_id FROM live_sessions WHERE id = $1::uuid FOR UPDATE",
                    event.session_id,
                )
                if sess is None:
                    logger.warning("Unknown live session event: %s", event.session_id)
                    return
                if str(sess["user_id"]) != event.user_id:
                    logger.warning("Live event user does not match, skipped: %s", event.session_id)
                    return

                inserted = await conn.fetchval(
                    """
                    INSERT INTO live_session_events
                        (event_id, event_sequence, session_id, user_id, status, event_type,
                         message, payload_json, error_code, error_message)
                    VALUES ($1, $2, $3::uuid, $4::uuid, $5, $6, $7, $8::jsonb, $9, $10)
                    ON CONFLICT (event_id) DO NOTHING
                    RETURNING id
                    """,
                    event.event_id, int(event.event_sequence), event.session_id, event.user_id,
                    event.status, event.type, event.message,
                    _json(event.payload), event.error_code, event.error_message,
                )
                if inserted is None:
                    return  # duplicate event

                if event.type == "trade_closed":
                    await self._upsert_trade(conn, event)

    async def _upsert_trade(self, conn: asyncpg.Connection, event: LiveSessionEventMessage):
        row = _trade_payload_to_row(event.payload)
        if row is None:
            return
        await conn.execute(
            """
            INSERT INTO live_session_trade_rows
                (session_id, user_id, trade_id, entry_ts, exit_ts, side, entry_price, exit_price,
                 gross_bps, fee_bps, net_bps, hold_bars, status,
                 entry_reason_code, close_reason_code, spread_bps, slippage_bps, est_cost_bps)
            VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18)
            ON CONFLICT (session_id, trade_id) DO UPDATE SET
                exit_ts = EXCLUDED.exit_ts, exit_price = EXCLUDED.exit_price,
                gross_bps = EXCLUDED.gross_bps, fee_bps = EXCLUDED.fee_bps, net_bps = EXCLUDED.net_bps,
                hold_bars = EXCLUDED.hold_bars, status = EXCLUDED.status,
                close_reason_code = EXCLUDED.close_reason_code, updated_at = NOW()
            """,
            event.session_id, event.user_id, row["trade_id"], row["entry_ts"], row["exit_ts"],
            row["side"], row["entry_price"], row["exit_price"], row["gross_bps"], row["fee_bps"],
            row["net_bps"], row["hold_bars"], row["status"], row["entry_reason_code"],
            row["close_reason_code"], row["spread_bps"], row["slippage_bps"], row["est_cost_bps"],
        )


def _trade_payload_to_row(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return None
    trade_id = str(payload.get("trade_id") or "").strip()
    if not trade_id:
        return None
    side_raw = payload.get("side")
    if isinstance(side_raw, (int, float)):
        side = "long" if float(side_raw) > 0 else "short"
    else:
        side = "long" if str(side_raw).strip().lower() in {"long", "1", "+1"} else "short"
    net_bps = _f(payload.get("net_bps", payload.get("realized_net_bps")))
    status = "win" if net_bps > 0 else ("loss" if net_bps < 0 else "flat")
    return {
        "trade_id": trade_id,
        "entry_ts": _ms_to_dt(payload.get("entry_ts")),
        "exit_ts": _ms_to_dt(payload.get("exit_ts")),
        "side": side,
        "entry_price": _f(payload.get("entry_price")),
        "exit_price": _f(payload.get("exit_price")),
        "gross_bps": _f(payload.get("gross_bps", payload.get("gross_return_bps"))),
        "fee_bps": _f(payload.get("fee_bps")),
        "net_bps": net_bps,
        "hold_bars": int(_f(payload.get("holding_bars", payload.get("hold_bars")))),
        "status": status,
        "entry_reason_code": _s(payload.get("entry_reason_code")),
        "close_reason_code": _s(payload.get("exit_reason_code", payload.get("close_reason_code"))),
        "spread_bps": _of(payload.get("spread_bps")),
        "slippage_bps": _of(payload.get("slippage_bps")),
        "est_cost_bps": _of(payload.get("est_cost_bps", payload.get("realized_cost_bps"))),
    }


def _ms_to_dt(value: Any) -> Optional[datetime]:
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def _f(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _of(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _s(value: Any) -> Optional[str]:
    s = str(value or "").strip()
    return s or None


def _json(value: Any) -> str:
    import json
    try:
        return json.dumps(value, ensure_ascii=True, default=str)
    except Exception:
        return "{}"


async def _ack(msg):
    try:
        await msg.ack()
    except Exception:
        pass


async def _nak(msg):
    try:
        await msg.nak(delay=1.0)
    except Exception:
        pass
