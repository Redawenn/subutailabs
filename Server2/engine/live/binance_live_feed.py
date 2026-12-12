"""Binance Futures live data feed (aiohttp WS + REST).

Responsibilities:
- Multiplex several streams over a single COMBINED WebSocket connection
  (aggTrade, kline_1m, markPrice@1s) -- dynamic SUBSCRIBE/UNSUBSCRIBE.
- Automatic reconnect on disconnects + resubscribe to the active streams.
- REST helpers for warm-up / metrics (/fapi/v1/klines, markPriceKlines,
  premiumIndexKlines, fundingRate, /futures/data/* metrics).
- Reference counting per (symbol, channel): the first subscriber opens the WS
  subscription and the last one to leave closes it. (This makes the shared hub the single producer.)

This module ONLY fetches raw events; building bars is live_aggregator's job.
aiohttp is an existing dependency (same as tools/source_precompute). It runs
in-process in the worker process (not Docker).

NOTE: network I/O is not unit-tested here; the pure helpers (stream names, message
parsing, bar close) are tested separately (test_binance_live_feed_helpers.py).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Set, Tuple

import aiohttp

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WS_BASE = "wss://fstream.binance.com/market/stream"
REST_BASE = "https://fapi.binance.com"

# Channel names -- Binance stream suffixes.
CH_AGGTRADE = "aggTrade"
CH_KLINE_1M = "kline_1m"
CH_MARKPRICE = "markPrice@1s"

# Event types -- the normalized type passed to callbacks.
EV_AGGTRADE = "aggtrade"
EV_KLINE_1M = "kline_1m"
EV_MARKPRICE = "markprice"

_CHANNEL_TO_EVENT = {
    CH_AGGTRADE: EV_AGGTRADE,
    CH_KLINE_1M: EV_KLINE_1M,
    CH_MARKPRICE: EV_MARKPRICE,
}

# Callback signature: (event_type, symbol, payload_dict) -> Awaitable
FeedCallback = Callable[[str, str, Dict[str, Any]], Awaitable[None]]


# ---------------------------------------------------------------------------
# Pure helpers (no network I/O -> unit-testable)
# ---------------------------------------------------------------------------

def stream_name(symbol: str, channel: str) -> str:
    """Binance combined-stream name: '<symbol-lower>@<channel>'."""
    sym = str(symbol or "").strip().lower()
    ch = str(channel or "").strip()
    if not sym or not ch:
        raise ValueError("symbol and channel are required")
    return f"{sym}@{ch}"


def combined_stream_url(streams: Sequence[str], *, ws_base: str = WS_BASE) -> str:
    """Turns several streams into a single combined WS URL."""
    base = str(ws_base or WS_BASE).rstrip("/")
    cleaned = [str(s).strip() for s in streams if str(s).strip()]
    if not cleaned:
        return base
    return f"{base}?streams={'/'.join(cleaned)}"


def parse_combined_message(raw: str) -> Optional[Tuple[str, str, str, Dict[str, Any]]]:
    """Parses a combined-stream message as (stream, symbol, channel, data).

    Combined format: {"stream": "btcusdt@aggTrade", "data": {...}}. Returns None if the
    stream type cannot be resolved (control/pong messages are skipped silently).
    """
    try:
        msg = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(msg, dict):
        return None
    stream = msg.get("stream")
    data = msg.get("data")
    if not isinstance(stream, str) or not isinstance(data, dict):
        return None
    if "@" not in stream:
        return None
    sym, _, channel = stream.partition("@")
    return stream, sym.upper(), channel, data


def event_type_for_channel(channel: str) -> Optional[str]:
    return _CHANNEL_TO_EVENT.get(str(channel).strip())


def is_kline_closed(kline_data: Dict[str, Any]) -> bool:
    """Whether the candle closed in the @kline_1m payload (k.x == true)."""
    k = kline_data.get("k")
    if not isinstance(k, dict):
        return False
    return bool(k.get("x"))


# ---------------------------------------------------------------------------
# Feed
# ---------------------------------------------------------------------------

class BinanceLiveFeed:
    """A single combined WS + REST; ref-counted dynamic subscriptions."""

    def __init__(
        self,
        *,
        ws_base: str = WS_BASE,
        rest_base: str = REST_BASE,
        reconnect_initial_sec: float = 1.0,
        reconnect_max_sec: float = 30.0,
        rest_timeout_sec: float = 20.0,
    ) -> None:
        self._ws_base = ws_base
        self._rest_base = rest_base.rstrip("/")
        self._reconnect_initial = float(reconnect_initial_sec)
        self._reconnect_max = float(reconnect_max_sec)
        self._rest_timeout = aiohttp.ClientTimeout(total=float(rest_timeout_sec))

        # (symbol, channel) -> refcount
        self._refcounts: Dict[Tuple[str, str], int] = {}
        self._active_streams: Set[str] = set()
        self._callbacks: List[FeedCallback] = []

        self._session: Optional[aiohttp.ClientSession] = None
        self._ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self._ws_task: Optional[asyncio.Task] = None
        self._sub_id = 0
        self._lock = asyncio.Lock()
        self._stopped = asyncio.Event()
        self._connected = asyncio.Event()

    # -- lifecycle --------------------------------------------------------

    async def start(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        self._stopped.clear()
        if self._ws_task is None or self._ws_task.done():
            self._ws_task = asyncio.create_task(self._run_ws_loop(), name="binance-live-ws")

    async def stop(self) -> None:
        self._stopped.set()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
        if self._ws_task is not None:
            self._ws_task.cancel()
            await asyncio.gather(self._ws_task, return_exceptions=True)
            self._ws_task = None
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None
        self._ws = None
        self._connected.clear()

    # -- subscriptions (ref-count) ----------------------------------------

    def add_callback(self, callback: FeedCallback) -> None:
        self._callbacks.append(callback)

    async def subscribe(self, symbol: str, channels: Sequence[str]) -> None:
        """Registers interest in the given (symbol, channel) pairs (refcount++)."""
        symbol = str(symbol).upper().strip()
        new_streams: List[str] = []
        async with self._lock:
            for ch in channels:
                key = (symbol, ch)
                cur = self._refcounts.get(key, 0)
                self._refcounts[key] = cur + 1
                if cur == 0:
                    name = stream_name(symbol, ch)
                    self._active_streams.add(name)
                    new_streams.append(name)
            if new_streams and self._ws is not None and not self._ws.closed:
                await self._send_sub("SUBSCRIBE", new_streams)

    async def unsubscribe(self, symbol: str, channels: Sequence[str]) -> None:
        """Releases interest (refcount--); closes streams that drop to 0."""
        symbol = str(symbol).upper().strip()
        drop_streams: List[str] = []
        async with self._lock:
            for ch in channels:
                key = (symbol, ch)
                cur = self._refcounts.get(key, 0)
                if cur <= 1:
                    self._refcounts.pop(key, None)
                    name = stream_name(symbol, ch)
                    self._active_streams.discard(name)
                    drop_streams.append(name)
                else:
                    self._refcounts[key] = cur - 1
            if drop_streams and self._ws is not None and not self._ws.closed:
                await self._send_sub("UNSUBSCRIBE", drop_streams)

    async def _send_sub(self, method: str, streams: List[str]) -> None:
        if not streams or self._ws is None:
            return
        self._sub_id += 1
        await self._ws.send_str(
            json.dumps({"method": method, "params": list(streams), "id": self._sub_id})
        )

    # -- WS loop -----------------------------------------------------------

    async def _run_ws_loop(self) -> None:
        backoff = self._reconnect_initial
        while not self._stopped.is_set():
            try:
                async with self._lock:
                    initial = sorted(self._active_streams)
                url = combined_stream_url(initial, ws_base=self._ws_base)
                assert self._session is not None
                async with self._session.ws_connect(url, heartbeat=30.0) as ws:
                    self._ws = ws
                    self._connected.set()
                    backoff = self._reconnect_initial
                    logger.info("Binance WS connected - stream_count=%s", len(initial))
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self._handle_text(msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # network error -> reconnect
                logger.warning("Binance WS error, reconnecting: %s", exc)
            finally:
                self._connected.clear()
                self._ws = None
            if self._stopped.is_set():
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, self._reconnect_max)

    async def _handle_text(self, raw: str) -> None:
        parsed = parse_combined_message(raw)
        if parsed is None:
            return
        _stream, symbol, channel, data = parsed
        event_type = event_type_for_channel(channel)
        if event_type is None:
            return
        # kline_1m: forward only CLOSED candles (no look-ahead).
        if event_type == EV_KLINE_1M and not is_kline_closed(data):
            return
        for cb in list(self._callbacks):
            try:
                await cb(event_type, symbol, data)
            except Exception as exc:
                logger.warning("Feed callback error (%s %s): %s", event_type, symbol, exc)

    # -- REST helpers (warm-up / metrics) --------------------------------

    async def _get_json(self, path: str, params: Dict[str, Any]) -> Any:
        assert self._session is not None, "feed start() was not called"
        url = f"{self._rest_base}{path}"
        last_exc: Optional[Exception] = None
        for attempt in range(4):
            try:
                async with self._session.get(url, params=params, timeout=self._rest_timeout) as resp:
                    resp.raise_for_status()
                    return await resp.json()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc
                await asyncio.sleep(min(2.0 ** attempt, 8.0))
        raise RuntimeError(f"REST failed: {path} ({last_exc})")

    async def fetch_klines(
        self, *, symbol: str, interval: str, limit: int = 500, end_time_ms: Optional[int] = None
    ) -> List[list]:
        params: Dict[str, Any] = {"symbol": symbol.upper(), "interval": interval, "limit": int(limit)}
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        return await self._get_json("/fapi/v1/klines", params)

    async def fetch_agg_trades(
        self, *, symbol: str, limit: int = 1000, end_time_ms: Optional[int] = None
    ) -> List[dict]:
        """The last N aggregate trades (`/fapi/v1/aggTrades`). Futures has NO 1s klines; for the chart's
        1s granularity it returns the SAME fields (p/q/T) as the live aggTrade stream. limit<=1000."""
        params: Dict[str, Any] = {"symbol": symbol.upper(), "limit": min(int(limit), 1000)}
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        return await self._get_json("/fapi/v1/aggTrades", params)

    async def fetch_mark_price_klines(
        self, *, symbol: str, interval: str, limit: int = 500, end_time_ms: Optional[int] = None
    ) -> List[list]:
        params: Dict[str, Any] = {"symbol": symbol.upper(), "interval": interval, "limit": int(limit)}
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        return await self._get_json("/fapi/v1/markPriceKlines", params)

    async def fetch_premium_index_klines(
        self, *, symbol: str, interval: str, limit: int = 500, end_time_ms: Optional[int] = None
    ) -> List[list]:
        params: Dict[str, Any] = {"symbol": symbol.upper(), "interval": interval, "limit": int(limit)}
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        return await self._get_json("/fapi/v1/premiumIndexKlines", params)

    async def fetch_funding_rate(self, *, symbol: str, limit: int = 100) -> List[dict]:
        return await self._get_json(
            "/fapi/v1/fundingRate", {"symbol": symbol.upper(), "limit": int(limit)}
        )

    async def fetch_open_interest_hist(
        self, *, symbol: str, period: str = "5m", limit: int = 500
    ) -> List[dict]:
        return await self._get_json(
            "/futures/data/openInterestHist",
            {"symbol": symbol.upper(), "period": period, "limit": int(limit)},
        )

    async def fetch_top_long_short_account_ratio(
        self, *, symbol: str, period: str = "5m", limit: int = 500
    ) -> List[dict]:
        return await self._get_json(
            "/futures/data/topLongShortAccountRatio",
            {"symbol": symbol.upper(), "period": period, "limit": int(limit)},
        )

    async def fetch_top_long_short_position_ratio(
        self, *, symbol: str, period: str = "5m", limit: int = 500
    ) -> List[dict]:
        return await self._get_json(
            "/futures/data/topLongShortPositionRatio",
            {"symbol": symbol.upper(), "period": period, "limit": int(limit)},
        )

    async def fetch_global_long_short_account_ratio(
        self, *, symbol: str, period: str = "5m", limit: int = 500
    ) -> List[dict]:
        return await self._get_json(
            "/futures/data/globalLongShortAccountRatio",
            {"symbol": symbol.upper(), "period": period, "limit": int(limit)},
        )

    async def fetch_taker_long_short_ratio(
        self, *, symbol: str, period: str = "5m", limit: int = 500
    ) -> List[dict]:
        return await self._get_json(
            "/futures/data/takerlongshortRatio",
            {"symbol": symbol.upper(), "period": period, "limit": int(limit)},
        )
