"""SharedLiveDataHub -- process-singleton SHARED live data hub.

Each (symbol, tf, source-group) bar is produced ONCE and distributed with asyncio fan-out
to every session that needs it. There is NO separate feed per user/session: a single
BinanceLiveFeed multiplexes and the hub keeps ref-counts.

Raw feed events -> converted to normalized bars with the pure live_aggregator functions
(parity with replay). tf bar closes are derived from the 1m kline close flag (k.x==true).

This module only produces/distributes data; prediction/decision/broker are the session supervisor's job.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Sequence, Set, Tuple

# In-process import of the engine code (Server2 root on the path).
_SERVER2_ROOT = Path(__file__).resolve().parents[3]
if str(_SERVER2_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVER2_ROOT))

from engine.live import binance_live_feed as feed_mod  # noqa: E402
from engine.live.binance_live_feed import BinanceLiveFeed  # noqa: E402
from engine.live.live_aggregator import (  # noqa: E402
    build_aggtrade_bar,
    build_klines_1m_bar,
    build_markprice_bar,
    build_metrics_bar,
)

logger = logging.getLogger(__name__)

TfBarCallback = Callable[[int, Dict[str, Any]], Awaitable[None]]   # (bar_open_ms, group_rows)
QuoteCallback = Callable[[Any], Awaitable[None]]                   # (quote_1m_frame)
ChartCandleCallback = Callable[[Dict[str, Any]], Awaitable[None]]  # ({t,o,h,l,c,v,closed})

ONE_MIN_MS = 60_000
ONE_SEC_MS = 1_000
METRICS_BASE_MS = 5 * ONE_MIN_MS
METRICS_POLL_LIMIT = 3
# Chart flush: closed 1s candles are published at most ~250ms after this interval.
CHART_FLUSH_INTERVAL_SEC = 0.25

# Channel mapping: which source group needs which WS channel.
_GROUP_CHANNELS = {
    "aggtrade": feed_mod.CH_AGGTRADE,
    "markprice": feed_mod.CH_MARKPRICE,
    # metrics come via REST (there is no WS channel).
}


class _SymbolState:
    """Live accumulator for one symbol (shared by all timeframes)."""

    def __init__(self, *, max_window_ms: int) -> None:
        self.trades: "deque[dict]" = deque()
        self.max_window_ms = int(max_window_ms)
        self.markprices: "deque[dict]" = deque()
        self.last_markprice: Optional[Dict[str, float]] = None
        self.last_metrics: Optional[Dict[str, float]] = None
        # tf_ms -> required source-group set (union)
        self.tf_groups: Dict[int, Set[str]] = {}
        # Chart: open second (ms) -> [o,h,l,c,v]. Accumulates in O(1) as ticks arrive; the flush
        # loop publishes and pops the closed seconds (the huge trades deque is not scanned).
        self.chart_buckets: Dict[int, list] = {}

    def prune_trades(self, now_ms: int) -> None:
        cutoff = int(now_ms) - self.max_window_ms - ONE_MIN_MS
        while self.trades and int(self.trades[0].get("T", 0)) < cutoff:
            self.trades.popleft()
        while self.markprices and int(self.markprices[0].get("event_time_ms", 0)) < cutoff:
            self.markprices.popleft()


class SharedLiveDataHub:
    def __init__(
        self,
        *,
        feed: Optional[BinanceLiveFeed] = None,
        metrics_poll_interval_sec: float = 300.0,
        max_tf_ms: int = 4 * 60 * 60 * 1000,
    ) -> None:
        self._feed = feed or BinanceLiveFeed()
        self._metrics_poll_interval = float(metrics_poll_interval_sec)
        self._max_tf_ms = int(max_tf_ms)

        self._states: Dict[str, _SymbolState] = {}
        # (symbol, tf_ms) -> set[callback]
        self._tf_subs: Dict[Tuple[str, int], Set[TfBarCallback]] = {}
        # symbol -> set[callback]
        self._quote_subs: Dict[str, Set[QuoteCallback]] = {}
        # symbol -> set[chart callback] (1s candle fan-out; separate from the model/broker)
        self._chart_subs: Dict[str, Set[ChartCandleCallback]] = {}
        # symbol -> metrics poll task
        self._metrics_tasks: Dict[str, asyncio.Task] = {}
        self._chart_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        self._feed.add_callback(self._on_feed_event)
        await self._feed.start()
        self._chart_task = asyncio.create_task(self._chart_flush_loop(), name="hub-chart-flush")
        self._started = True
        logger.info("SharedLiveDataHub started")

    async def stop(self) -> None:
        for task in list(self._metrics_tasks.values()):
            task.cancel()
        await asyncio.gather(*self._metrics_tasks.values(), return_exceptions=True)
        self._metrics_tasks.clear()
        if self._chart_task is not None:
            self._chart_task.cancel()
            await asyncio.gather(self._chart_task, return_exceptions=True)
            self._chart_task = None
        await self._feed.stop()
        self._started = False

    @property
    def feed(self) -> BinanceLiveFeed:
        return self._feed

    # -- subscriptions (over the ref-counted feed) ------------------------

    async def register(
        self,
        *,
        symbol: str,
        timeframe_ms: int,
        required_groups: Sequence[str],
        on_tf_bar: TfBarCallback,
        on_quote_1m: QuoteCallback,
    ) -> None:
        symbol = str(symbol).upper().strip()
        tf_ms = int(timeframe_ms)
        groups = {str(g).strip().lower() for g in required_groups if str(g).strip()}
        async with self._lock:
            state = self._states.get(symbol)
            if state is None:
                state = _SymbolState(max_window_ms=self._max_tf_ms)
                self._states[symbol] = state
            state.tf_groups.setdefault(tf_ms, set()).update(groups)

            self._tf_subs.setdefault((symbol, tf_ms), set()).add(on_tf_bar)
            self._quote_subs.setdefault(symbol, set()).add(on_quote_1m)

            # Feed channels: always kline_1m (bar clock + quotes), plus channels per group.
            channels = [feed_mod.CH_KLINE_1M]
            for group in groups:
                ch = _GROUP_CHANNELS.get(group)
                if ch:
                    channels.append(ch)
            await self._feed.subscribe(symbol, channels)

            if "metrics" in groups and symbol not in self._metrics_tasks:
                self._metrics_tasks[symbol] = asyncio.create_task(
                    self._metrics_poll_loop(symbol), name=f"metrics-poll-{symbol}"
                )

    async def unregister(
        self,
        *,
        symbol: str,
        timeframe_ms: int,
        required_groups: Sequence[str],
        on_tf_bar: TfBarCallback,
        on_quote_1m: QuoteCallback,
    ) -> None:
        symbol = str(symbol).upper().strip()
        tf_ms = int(timeframe_ms)
        groups = {str(g).strip().lower() for g in required_groups if str(g).strip()}
        async with self._lock:
            subs = self._tf_subs.get((symbol, tf_ms))
            if subs:
                subs.discard(on_tf_bar)
                if not subs:
                    self._tf_subs.pop((symbol, tf_ms), None)
            qsubs = self._quote_subs.get(symbol)
            if qsubs:
                qsubs.discard(on_quote_1m)
                if not qsubs:
                    self._quote_subs.pop(symbol, None)

            channels = [feed_mod.CH_KLINE_1M]
            for group in groups:
                ch = _GROUP_CHANNELS.get(group)
                if ch:
                    channels.append(ch)
            await self._feed.unsubscribe(symbol, channels)

            # clean up if no other tf subscriber remains for the symbol
            symbol_has_tf = any(s == symbol for (s, _tf) in self._tf_subs.keys())
            if not symbol_has_tf and symbol not in self._chart_subs:
                task = self._metrics_tasks.pop(symbol, None)
                if task is not None:
                    task.cancel()
                self._states.pop(symbol, None)

    # -- chart subscription (1s candles; separate from the model/broker path) --

    async def register_chart(self, *, symbol: str, on_candle: ChartCandleCallback) -> None:
        symbol = str(symbol).upper().strip()
        async with self._lock:
            if symbol not in self._states:
                self._states[symbol] = _SymbolState(max_window_ms=self._max_tf_ms)
            self._chart_subs.setdefault(symbol, set()).add(on_candle)
            # Ensure the aggTrade stream (ref-counted; idempotent even if the model is already subscribed).
            await self._feed.subscribe(symbol, [feed_mod.CH_AGGTRADE])

    async def unregister_chart(self, *, symbol: str, on_candle: ChartCandleCallback) -> None:
        symbol = str(symbol).upper().strip()
        async with self._lock:
            subs = self._chart_subs.get(symbol)
            if subs:
                subs.discard(on_candle)
                if not subs:
                    self._chart_subs.pop(symbol, None)
                    st = self._states.get(symbol)
                    if st is not None:
                        st.chart_buckets.clear()
            await self._feed.unsubscribe(symbol, [feed_mod.CH_AGGTRADE])

    # -- feed event routing ----------------------------------------------

    async def _on_feed_event(self, event_type: str, symbol: str, data: Dict[str, Any]) -> None:
        state = self._states.get(symbol)
        if state is None:
            return
        if event_type == feed_mod.EV_AGGTRADE:
            state.trades.append(dict(data))
            # 1s chart candle accumulation (only for symbols with a chart subscriber; O(1)).
            if symbol in self._chart_subs:
                self._accumulate_chart_tick(state, data)
        elif event_type == feed_mod.EV_MARKPRICE:
            event_time_ms = _to_int(data.get("E"))
            if event_time_ms <= 0:
                logger.warning("markPrice event_time missing/invalid (%s): %s", symbol, data)
                return
            state.last_markprice = {
                "event_time_ms": event_time_ms,
                "mark": _to_float(data.get("p")),
                "index": _to_float(data.get("i")),
                "funding": _to_float(data.get("r")),
            }
            state.markprices.append(dict(state.last_markprice))
            state.prune_trades(event_time_ms)
        elif event_type == feed_mod.EV_KLINE_1M:
            await self._on_kline_1m_closed(symbol, state, data)

    async def _on_kline_1m_closed(self, symbol: str, state: _SymbolState, data: Dict[str, Any]) -> None:
        kline = data.get("k") if isinstance(data.get("k"), dict) else data
        try:
            quote_bar = build_klines_1m_bar(kline=kline, symbol=symbol)
        except Exception as exc:
            logger.warning("Could not build the 1m kline bar (%s): %s", symbol, exc)
            quote_bar = None

        if quote_bar is not None:
            for cb in list(self._quote_subs.get(symbol, set())):
                await _safe_call(cb, quote_bar)

        t = int(_to_float(kline.get("t")))  # 1m open_time
        state.prune_trades(t + ONE_MIN_MS)

        # For each active tf, did this 1m close also close the tf bar?
        for tf_ms, groups in list(state.tf_groups.items()):
            if (t + ONE_MIN_MS) % tf_ms != 0:
                continue
            bar_open = (t + ONE_MIN_MS) - tf_ms
            group_rows = self._build_group_rows(symbol, state, bar_open, tf_ms, groups)
            for cb in list(self._tf_subs.get((symbol, tf_ms), set())):
                await _safe_call(cb, bar_open, group_rows)

    def _build_group_rows(
        self, symbol: str, state: _SymbolState, bar_open: int, tf_ms: int, groups: Set[str]
    ) -> Dict[str, Any]:
        group_rows: Dict[str, Any] = {}
        if "aggtrade" in groups:
            window = [
                tr for tr in state.trades
                if bar_open <= int(_to_float(tr.get("T"))) < bar_open + tf_ms
            ]
            try:
                group_rows["aggtrade"] = build_aggtrade_bar(
                    events=window, symbol=symbol, bar_open_ms=bar_open, timeframe_ms=tf_ms
                )
            except Exception as exc:
                logger.warning("Could not build the aggtrade bar (%s): %s", symbol, exc)
        if "markprice" in groups:
            markprice = _latest_markprice_for_bar(state, bar_open=bar_open, tf_ms=tf_ms)
            if markprice is None:
                logger.warning("No fresh markprice sample for the bar (%s, bar_open=%s)", symbol, bar_open)
            else:
                try:
                    group_rows["markprice"] = build_markprice_bar(
                        mark_price=markprice["mark"],
                        index_price=markprice["index"],
                        funding_rate=markprice["funding"],
                        symbol=symbol, bar_open_ms=bar_open, timeframe_ms=tf_ms,
                    )
                except Exception as exc:
                    logger.warning("Could not build the markprice bar (%s): %s", symbol, exc)
        if "metrics" in groups:
            metrics = _metrics_for_bar(state, bar_open=bar_open, tf_ms=tf_ms)
            if metrics is None:
                logger.warning("No aligned REST metrics sample for the bar (%s, bar_open=%s)", symbol, bar_open)
            else:
                try:
                    group_rows["metrics"] = build_metrics_bar(
                        raw_values=metrics, symbol=symbol,
                        bar_open_ms=bar_open, timeframe_ms=tf_ms,
                    )
                except Exception as exc:
                    logger.warning("Could not build the metrics bar (%s): %s", symbol, exc)
        return group_rows

    # -- 1s chart candle building -----------------------------------------

    def _accumulate_chart_tick(self, state: _SymbolState, data: Dict[str, Any]) -> None:
        """Adds a single aggTrade tick to its 1s bucket (O(1))."""
        t = _to_int(data.get("T"))
        price = _to_float(data.get("p"))
        qty = _to_float(data.get("q"))
        if t <= 0 or price <= 0:
            return
        sec = (t // ONE_SEC_MS) * ONE_SEC_MS
        b = state.chart_buckets.get(sec)
        if b is None:
            state.chart_buckets[sec] = [price, price, price, price, qty]  # o,h,l,c,v
        else:
            if price > b[1]:
                b[1] = price
            if price < b[2]:
                b[2] = price
            b[3] = price
            b[4] += qty

    async def _chart_flush_loop(self) -> None:
        """Every ~250ms: publishes the closed 1s buckets (before the current second) as candles."""
        while True:
            try:
                await asyncio.sleep(CHART_FLUSH_INTERVAL_SEC)
                cur_sec = (int(time.time() * 1000) // ONE_SEC_MS) * ONE_SEC_MS
                for symbol in list(self._chart_subs.keys()):
                    state = self._states.get(symbol)
                    if state is None or not state.chart_buckets:
                        continue
                    closed = sorted(s for s in state.chart_buckets if s < cur_sec)
                    for sec in closed:
                        b = state.chart_buckets.pop(sec, None)
                        if b is None:
                            continue
                        candle = {
                            "t": int(sec), "o": b[0], "h": b[1],
                            "l": b[2], "c": b[3], "v": b[4], "closed": True,
                        }
                        for cb in list(self._chart_subs.get(symbol, set())):
                            await _safe_call(cb, candle)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Chart flush loop error: %s", exc)

    # -- metrics REST poll ----------------------------------------------

    async def _metrics_poll_loop(self, symbol: str) -> None:
        while True:
            try:
                values = await self._fetch_metrics_canonical(symbol)
                state = self._states.get(symbol)
                if state is not None and values:
                    state.last_metrics = values
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("metrics poll error (%s): %s", symbol, exc)
            await asyncio.sleep(self._metrics_poll_interval)

    async def _fetch_metrics_canonical(self, symbol: str) -> Dict[str, float]:
        """Maps the latest metrics values from the REST endpoints to CANONICAL names.

        NOTE: this mapping must be validated against the real Binance daily metrics CSV header.
        Standard mapping: count_* = account-based, sum_* = position/volume-based.
        """
        feed = self._feed
        row_sets = {
            "oi": await feed.fetch_open_interest_hist(
                symbol=symbol, period="5m", limit=METRICS_POLL_LIMIT
            ),
            "top_acc": await feed.fetch_top_long_short_account_ratio(
                symbol=symbol, period="5m", limit=METRICS_POLL_LIMIT
            ),
            "top_pos": await feed.fetch_top_long_short_position_ratio(
                symbol=symbol, period="5m", limit=METRICS_POLL_LIMIT
            ),
            "glob": await feed.fetch_global_long_short_account_ratio(
                symbol=symbol, period="5m", limit=METRICS_POLL_LIMIT
            ),
            "taker": await feed.fetch_taker_long_short_ratio(
                symbol=symbol, period="5m", limit=METRICS_POLL_LIMIT
            ),
        }
        aligned = _align_metrics_rows(row_sets)
        if aligned is None:
            logger.warning("Could not align the metrics endpoint timestamps (%s)", symbol)
            return {}
        return {
            "_timestamp_ms": float(aligned["timestamp_ms"]),
            "sum_open_interest": _to_float(aligned["oi"].get("sumOpenInterest")),
            "sum_open_interest_value": _to_float(aligned["oi"].get("sumOpenInterestValue")),
            "count_toptrader_long_short_ratio": _to_float(aligned["top_acc"].get("longShortRatio")),
            "sum_toptrader_long_short_ratio": _to_float(aligned["top_pos"].get("longShortRatio")),
            "count_long_short_ratio": _to_float(aligned["glob"].get("longShortRatio")),
            "sum_taker_long_short_vol_ratio": _to_float(aligned["taker"].get("buySellRatio")),
        }


async def _safe_call(cb, *args) -> None:
    try:
        await cb(*args)
    except Exception as exc:  # one session callback must not affect the others
        logger.warning("Hub fan-out callback error: %s", exc)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _to_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _metric_timestamp_ms(row: Any) -> int:
    if not isinstance(row, dict):
        return 0
    for key in ("timestamp", "time", "T", "E", "createTime", "create_time"):
        raw = _to_int(row.get(key))
        if raw > 0:
            return (raw // METRICS_BASE_MS) * METRICS_BASE_MS
    return 0


def _rows_by_metric_timestamp(rows: Any) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        ts = _metric_timestamp_ms(row)
        if ts > 0 and isinstance(row, dict):
            out[ts] = row
    return out


def _align_metrics_rows(row_sets: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    indexed = {name: _rows_by_metric_timestamp(rows) for name, rows in row_sets.items()}
    if any(not rows for rows in indexed.values()):
        return None
    common: Optional[Set[int]] = None
    for rows in indexed.values():
        keys = set(rows.keys())
        common = keys if common is None else common.intersection(keys)
    if not common:
        return None
    ts = max(common)
    aligned: Dict[str, Any] = {"timestamp_ms": int(ts)}
    for name, rows in indexed.items():
        aligned[name] = rows[ts]
    return aligned


def _latest_markprice_for_bar(
    state: _SymbolState, *, bar_open: int, tf_ms: int
) -> Optional[Dict[str, float]]:
    bar_open = int(bar_open)
    bar_end = bar_open + int(tf_ms)
    for row in reversed(state.markprices):
        event_time_ms = int(row.get("event_time_ms", 0))
        if event_time_ms > bar_end:
            continue
        if event_time_ms < bar_open:
            return None
        return row
    return None


def _metrics_for_bar(
    state: _SymbolState, *, bar_open: int, tf_ms: int
) -> Optional[Dict[str, float]]:
    if not state.last_metrics:
        return None
    ts = int(_to_float(state.last_metrics.get("_timestamp_ms")))
    if ts <= 0:
        return None
    bar_open = int(bar_open)
    bar_end = bar_open + int(tf_ms)
    if ts < bar_open or ts > bar_end:
        return None
    if ts % int(tf_ms) != 0:
        return None
    return state.last_metrics
