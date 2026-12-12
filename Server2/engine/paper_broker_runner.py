import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    from settings import (
        DEFAULT_ARTIFACT_ROOT,
        DEFAULT_BAR_INTERVAL_MS,
        DEFAULT_EQUITY_FRACTION,
        DEFAULT_FORCE_CLOSE_ON_STOP,
        DEFAULT_INITIAL_BALANCE,
        DEFAULT_INPUT_TOPIC,
        DEFAULT_LEVERAGE,
        DEFAULT_REPLAY_DATA_DIR,
        LOG_PROGRESS_EVERY,
        TOPIC_PAPERBROKER_FILLS,
        TOPIC_PAPERBROKER_POSITIONS,
        TOPIC_PAPERBROKER_TRADES_CLOSED,
    )
    from market_data_paths import timeframe_to_ms
    from logging_runtime import get_logger
    from wallet import Wallet
except (ModuleNotFoundError, ImportError):
    from engine.settings import (
        DEFAULT_ARTIFACT_ROOT,
        DEFAULT_BAR_INTERVAL_MS,
        DEFAULT_EQUITY_FRACTION,
        DEFAULT_FORCE_CLOSE_ON_STOP,
        DEFAULT_INITIAL_BALANCE,
        DEFAULT_INPUT_TOPIC,
        DEFAULT_LEVERAGE,
        DEFAULT_REPLAY_DATA_DIR,
        LOG_PROGRESS_EVERY,
        TOPIC_PAPERBROKER_FILLS,
        TOPIC_PAPERBROKER_POSITIONS,
        TOPIC_PAPERBROKER_TRADES_CLOSED,
    )
    from engine.market_data_paths import timeframe_to_ms
    from engine.logging_runtime import get_logger
    from engine.wallet import Wallet


MAX_TS_MS = 9_223_372_036_854_775_000
EPS = 1e-12


@dataclass(frozen=True)
class QuoteRow:
    ts_ms: int
    best_bid_px: float
    best_bid_qty: float
    best_ask_px: float
    best_ask_qty: float
    spread_bps: float
    open_px: float = 0.0

    @property
    def mid_px(self) -> float:
        return (self.best_bid_px + self.best_ask_px) / 2.0


@dataclass
class OpenPosition:
    trade_id: str
    symbol: str
    side: int
    qty: float
    entry_ts: int
    entry_price: float
    entry_bid_px: float
    entry_ask_px: float
    entry_notional: float
    leverage: float
    planned_exit_ts: int
    holding_bars: int
    est_cost_bps_at_entry: float
    decision_fee_bps_at_entry: float
    decision_spread_bps_at_entry: float
    decision_slippage_bps_at_entry: float
    decision_timestamp: int
    model_id: Optional[str]
    source_mode: Optional[str]
    source_topic: Optional[str]
    entry_reason_code: str


class SymbolQuoteIndex:
    def __init__(self, df: pd.DataFrame):
        sorted_df = df.sort_values("timestamp").reset_index(drop=True)
        self.symbol = str(sorted_df["symbol"].iloc[0]).upper()
        self.timestamps = sorted_df["timestamp"].to_numpy(dtype=np.int64, copy=True)
        self.best_bid_px = sorted_df["best_bid_px"].to_numpy(dtype=np.float64, copy=True)
        self.best_bid_qty = sorted_df["best_bid_qty"].to_numpy(dtype=np.float64, copy=True)
        self.best_ask_px = sorted_df["best_ask_px"].to_numpy(dtype=np.float64, copy=True)
        self.best_ask_qty = sorted_df["best_ask_qty"].to_numpy(dtype=np.float64, copy=True)
        self.spread_bps = sorted_df["spread_bps"].to_numpy(dtype=np.float64, copy=True)
        # 1m OHLCV high/low: used for the TP/SL barrier scan. Without data it falls back to
        # close (best_bid_px) (high=low=close) -> the barrier degrades to close-crossing.
        if "high_px" in sorted_df.columns:
            self.high_px = sorted_df["high_px"].to_numpy(dtype=np.float64, copy=True)
        else:
            self.high_px = self.best_bid_px.copy()
        if "low_px" in sorted_df.columns:
            self.low_px = sorted_df["low_px"].to_numpy(dtype=np.float64, copy=True)
        else:
            self.low_px = self.best_bid_px.copy()
        # 1m OHLCV open: the entry fill happens at the next bar's open (to remove
        # look-ahead). Without data it falls back to close (best_bid_px).
        if "open_px" in sorted_df.columns:
            self.open_px = sorted_df["open_px"].to_numpy(dtype=np.float64, copy=True)
        else:
            self.open_px = self.best_bid_px.copy()

    def lookup_le(self, ts_ms: int) -> Optional[QuoteRow]:
        if self.timestamps.size == 0:
            return None
        idx = int(np.searchsorted(self.timestamps, int(ts_ms), side="right") - 1)
        if idx < 0:
            return None
        return QuoteRow(
            ts_ms=int(self.timestamps[idx]),
            best_bid_px=float(self.best_bid_px[idx]),
            best_bid_qty=float(self.best_bid_qty[idx]),
            best_ask_px=float(self.best_ask_px[idx]),
            best_ask_qty=float(self.best_ask_qty[idx]),
            spread_bps=float(self.spread_bps[idx]),
            open_px=float(self.open_px[idx]),
        )

    def last(self) -> Optional[QuoteRow]:
        if self.timestamps.size == 0:
            return None
        idx = int(self.timestamps.size - 1)
        return QuoteRow(
            ts_ms=int(self.timestamps[idx]),
            best_bid_px=float(self.best_bid_px[idx]),
            best_bid_qty=float(self.best_bid_qty[idx]),
            best_ask_px=float(self.best_ask_px[idx]),
            best_ask_qty=float(self.best_ask_qty[idx]),
            spread_bps=float(self.spread_bps[idx]),
            open_px=float(self.open_px[idx]),
        )

    def iter_bars(self, start_ts_incl: int, end_ts_excl: int):
        """Yields the 1m bars (ts, high, low) in [start_ts_incl, end_ts_excl) in
        chronological order. Hold window [entry, exit): the entry bar is included
        (entering at the open keeps us in the position for that bar), the exit bar is excluded (we exit at its open)."""
        if self.timestamps.size == 0 or end_ts_excl <= start_ts_incl:
            return
        lo = int(np.searchsorted(self.timestamps, int(start_ts_incl), side="left"))
        hi = int(np.searchsorted(self.timestamps, int(end_ts_excl), side="left"))
        for idx in range(lo, hi):
            yield (
                int(self.timestamps[idx]),
                float(self.high_px[idx]),
                float(self.low_px[idx]),
            )


class PaperBrokerRunner:
    def __init__(self):
        self.logger = get_logger(__name__)

        self.input_topic = DEFAULT_INPUT_TOPIC
        self.fills_topic = TOPIC_PAPERBROKER_FILLS
        self.trades_closed_topic = TOPIC_PAPERBROKER_TRADES_CLOSED
        self.positions_topic = TOPIC_PAPERBROKER_POSITIONS

        self.replay_data_dir = Path(DEFAULT_REPLAY_DATA_DIR).resolve()
        self.artifact_root = Path(DEFAULT_ARTIFACT_ROOT).resolve()
        # Wallet (balance-based sizing) parameters; the Wallet is built in configure.
        self.initial_balance = float(DEFAULT_INITIAL_BALANCE)
        self.equity_fraction = float(DEFAULT_EQUITY_FRACTION)
        self.leverage = float(DEFAULT_LEVERAGE)
        self.wallet: Optional[Wallet] = None
        self.force_close_on_stop = bool(DEFAULT_FORCE_CLOSE_ON_STOP)
        # Live (forward) mode: when True, configure does not load the whole 1m replay
        # parquet at start (the quote index starts empty); instead the quote index
        # grows with append_quote_bar on every new 1m bar. False for backtests.
        self.live_mode = False
        # TP/SL barrier mode config (from label_spec). None means the barrier is off and
        # the broker only closes on time/flip (old behavior).
        self.tp_sl: Optional[Dict[str, Any]] = None
        self.bar_interval_ms = int(DEFAULT_BAR_INTERVAL_MS)
        self.default_symbol = "BTCUSDT"
        self.start_ts: Optional[int] = None
        self.end_ts: Optional[int] = None

        self.session_id = self._generate_session_id()
        self.session_dir = self.artifact_root / self.session_id

        self.started = False
        self.processed_count = 0
        self.dropped_count = 0
        self.published_count = 0
        self.guarded_count = 0
        self.stale_guard_count = 0
        self.missing_quote_count = 0
        self.insufficient_quote_count = 0
        self.invalid_fill_guard_count = 0
        self.ruin_guard_count = 0
        self.insufficient_balance_guard_count = 0

        self.quote_index_by_symbol: Dict[str, SymbolQuoteIndex] = {}
        self.fee_schedule_by_symbol: Dict[str, List[Tuple[int, int, float]]] = {}
        self.replay_dataset_paths: Dict[str, Optional[str]] = {
            "klines": None,
            "fee_schedule": None,
            "trade": None,
            "markprice": None,
            "funding": None,
        }
        self.replay_dataset_rows: Dict[str, int] = {
            "klines": 0,
            "fee_schedule": 0,
            "trade": 0,
            "markprice": 0,
            "funding": 0,
        }

        self.positions: Dict[str, OpenPosition] = {}
        self.fills_records: List[Dict[str, Any]] = []
        self.trades_closed_records: List[Dict[str, Any]] = []
        self.positions_records: List[Dict[str, Any]] = []
        self._trade_seq = 0
        self._fill_seq = 0

        self.total_trades = 0
        self.win_trades = 0
        self.loss_trades = 0
        self.flat_trades = 0
        self.long_trades = 0
        self.short_trades = 0
        self.flip_count = 0

        self.gross_bps_sum = 0.0
        self.net_bps_sum = 0.0
        self.cumulative_net_bps = 0.0
        self.peak_cumulative_net_bps = 0.0
        self.max_drawdown_bps = 0.0

        self.gross_pnl_quote_sum = 0.0
        self.net_pnl_quote_sum = 0.0
        self.cumulative_net_pnl_quote = 0.0
        self.peak_cumulative_net_pnl_quote = 0.0
        self.max_drawdown_quote = 0.0

        self.hold_minutes_sum = 0.0
        self.hold_minutes_count = 0

        self.net_return_count = 0
        self.net_return_mean = 0.0
        self.net_return_m2 = 0.0
        self.downside_sq_sum = 0.0

        self.win_bps_sum = 0.0
        self.loss_bps_sum = 0.0
        self.best_trade_bps: Optional[float] = None
        self.worst_trade_bps: Optional[float] = None
        self.current_win_streak = 0
        self.max_win_streak = 0
        self.current_loss_streak = 0
        self.max_loss_streak = 0
        self.holding_ms_sum = 0.0
        self.first_entry_ts_ms: Optional[float] = None
        self.last_exit_ts_ms: Optional[float] = None

    async def configure(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        if self.started:
            raise ValueError("PaperBroker setup cannot be changed while it is running")
        if not isinstance(setup_args, dict):
            raise ValueError("setup_args must be a dict")

        input_topic_raw = setup_args.get("input_topic")
        self.input_topic = (
            str(input_topic_raw).strip()
            if (input_topic_raw is not None and str(input_topic_raw).strip())
            else DEFAULT_INPUT_TOPIC
        )

        data_dir_raw = self._as_optional_str(setup_args.get("data_dir"))
        artifact_root_raw = self._as_optional_str(setup_args.get("artifact_root"))
        session_id_raw = self._as_optional_str(setup_args.get("session_id"))
        symbol_raw = self._as_optional_str(setup_args.get("symbol"))
        if symbol_raw is not None:
            symbol_raw = symbol_raw.upper()

        if data_dir_raw:
            self.replay_data_dir = Path(data_dir_raw).expanduser().resolve()
        else:
            self.replay_data_dir = Path(DEFAULT_REPLAY_DATA_DIR).resolve()

        if artifact_root_raw:
            self.artifact_root = Path(artifact_root_raw).expanduser().resolve()
        else:
            self.artifact_root = Path(DEFAULT_ARTIFACT_ROOT).resolve()

        self.session_id = session_id_raw if session_id_raw else self._generate_session_id()
        self.session_dir = self.artifact_root / self.session_id
        self.default_symbol = symbol_raw if symbol_raw else self.default_symbol

        timeframe_raw = self._as_optional_str(setup_args.get("timeframe"))
        if timeframe_raw:
            self.bar_interval_ms = int(timeframe_to_ms(timeframe_raw))

        self.start_ts = self._as_optional_int(setup_args.get("start_ts"), "start_ts")
        self.end_ts = self._as_optional_int(setup_args.get("end_ts"), "end_ts")
        if self.start_ts is None:
            raise ValueError("start_ts is required")
        if self.end_ts is None:
            raise ValueError("end_ts is required")
        if self.start_ts is not None and self.start_ts < 0:
            raise ValueError("start_ts must not be negative")
        if self.end_ts is not None and self.end_ts < 0:
            raise ValueError("end_ts must not be negative")
        if (self.start_ts is not None) and (self.end_ts is not None) and (self.end_ts < self.start_ts):
            raise ValueError("end_ts must not be lower than start_ts")

        initial_balance = self._as_optional_float(setup_args.get("initial_balance"), "initial_balance")
        if initial_balance is not None:
            if initial_balance <= 0:
                raise ValueError("initial_balance must be positive")
            self.initial_balance = float(initial_balance)
        else:
            self.initial_balance = float(DEFAULT_INITIAL_BALANCE)

        equity_fraction = self._as_optional_float(setup_args.get("equity_fraction"), "equity_fraction")
        if equity_fraction is not None:
            if equity_fraction <= 0 or equity_fraction > 1.0:
                raise ValueError("equity_fraction must be in the range (0, 1]")
            self.equity_fraction = float(equity_fraction)
        else:
            self.equity_fraction = float(DEFAULT_EQUITY_FRACTION)

        leverage = self._as_optional_float(setup_args.get("leverage"), "leverage")
        if leverage is not None:
            if leverage < 1.0:
                raise ValueError("leverage must be >= 1")
            self.leverage = float(leverage)
        else:
            self.leverage = float(DEFAULT_LEVERAGE)

        force_close_on_stop = self._as_optional_bool(setup_args.get("force_close_on_stop"))
        self.force_close_on_stop = (
            bool(force_close_on_stop)
            if force_close_on_stop is not None
            else bool(DEFAULT_FORCE_CLOSE_ON_STOP)
        )

        self.tp_sl = self._parse_tp_sl_config(setup_args.get("tp_sl"))

        live_mode = self._as_optional_bool(setup_args.get("live_mode"))
        self.live_mode = bool(live_mode) if live_mode is not None else False

        self._reset_runtime_state()
        if self.live_mode:
            # Live: the replay parquet is not loaded; the quote index starts empty and is fed
            # by the warm-up + append_quote_bar on every new 1m bar.
            self.quote_index_by_symbol = {}
        else:
            self._load_replay_data()

        return {
            "input_topic": self.input_topic,
            "fills_topic": self.fills_topic,
            "trades_closed_topic": self.trades_closed_topic,
            "positions_topic": self.positions_topic,
            "data_dir": str(self.replay_data_dir),
            "artifact_root": str(self.artifact_root),
            "session_id": self.session_id,
            "initial_balance": self.initial_balance,
            "equity_fraction": self.equity_fraction,
            "leverage": self.leverage,
            "force_close_on_stop": self.force_close_on_stop,
            "tp_sl": dict(self.tp_sl) if self.tp_sl is not None else None,
            "start_ts": self.start_ts,
            "end_ts": self.end_ts,
            "quote_symbols": sorted(list(self.quote_index_by_symbol.keys())),
            "klines_symbols": sorted(list(self.quote_index_by_symbol.keys())),
            "dataset_paths": dict(self.replay_dataset_paths),
            "dataset_rows": dict(self.replay_dataset_rows),
        }

    async def start(self):
        if self.started:
            return
        self.started = True
        # Write the wallet's starting equity point (initial_balance @ start_ts) to the time series.
        if self.wallet is not None and self.start_ts is not None:
            self.wallet.start(int(self.start_ts))
        self.logger.info(
            "PaperBroker local start completed - "
            f"input_topic={self.input_topic}, fills_topic={self.fills_topic}, "
            f"trades_closed_topic={self.trades_closed_topic}, positions_topic={self.positions_topic}"
        )

    async def stop(self):
        self.started = False
        await self.finalize()

    async def finalize(self):
        if self.force_close_on_stop:
            await self._close_all_open_positions_on_stop()
        self._flush_artifacts()

    def append_quote_bar(self, quote_frame: pd.DataFrame) -> int:
        """In live mode, rebuilds the quote index from the window of the last N 1m OHLCV bars.

        `quote_frame`: window of live_aggregator.build_klines_1m_bar outputs
        (timestamp, symbol, price_open/high/low/close, price_volume). Uses the SAME
        _normalize_klines_dataframe + SymbolQuoteIndex path as the backtest's
        _load_replay_data -> identical quote schema/values (parity). Returns: row count.
        """
        if not self.live_mode:
            raise ValueError("append_quote_bar is only used in live_mode")
        if quote_frame is None or len(quote_frame) == 0:
            return 0
        normalized = self._normalize_klines_dataframe(quote_frame)
        if normalized.empty:
            return 0
        new_index: Dict[str, SymbolQuoteIndex] = {}
        for symbol, group in normalized.groupby("symbol", sort=True):
            if group.empty:
                continue
            new_index[str(symbol)] = SymbolQuoteIndex(group)
        self.quote_index_by_symbol = new_index
        self.replay_dataset_rows["klines"] = int(len(normalized))
        return int(len(normalized))

    async def process_decision_payload(
        self,
        payload: Dict[str, Any],
        *,
        source_topic: Optional[str] = None,
    ):
        event_data: Dict[str, Any] = {"data": dict(payload or {})}
        if source_topic is not None and str(source_topic).strip():
            event_data["msg_subject"] = str(source_topic).strip()
        await self.handle_decision_event(event_data)

    @staticmethod
    def _looks_like_decision(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        return ("action" in payload) and ("symbol" in payload) and ("timestamp" in payload)

    @classmethod
    def _extract_payload(cls, event_data: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(event_data, dict):
            return None

        raw_data = event_data.get("data", event_data)
        if cls._looks_like_decision(raw_data):
            return raw_data
        if isinstance(raw_data, dict):
            nested = raw_data.get("data")
            if cls._looks_like_decision(nested):
                return nested

        payload = event_data.get("payload")
        if cls._looks_like_decision(payload):
            return payload

        return None

    async def handle_decision_event(self, event_data: Dict[str, Any]):
        self.processed_count += 1

        try:
            payload = self._extract_payload(event_data)
            if payload is None:
                self.dropped_count += 1
                return

            symbol = str(payload.get("symbol", self.default_symbol)).upper().strip()
            if not symbol:
                symbol = self.default_symbol

            decision_ts = self._to_int(payload.get("timestamp"), default=0)
            if decision_ts <= 0:
                self.dropped_count += 1
                return
            execution_decision_ts = self._execution_ts_from_decision_ts(decision_ts)

            action = self._resolve_action(payload)
            holding_bars = max(1, self._to_int(payload.get("holding_bars"), default=3))

            await self._process_due_exits(symbol=symbol, upto_ts_ms=execution_decision_ts)
            await self._apply_decision(
                symbol=symbol,
                decision_ts=execution_decision_ts,
                decision_origin_ts=decision_ts,
                action=action,
                holding_bars=holding_bars,
                payload=payload,
                source_topic=str(event_data.get("msg_subject", "")).strip() or self.input_topic,
            )

            if self.processed_count % LOG_PROGRESS_EVERY == 0:
                self.logger.info(
                    "PaperBroker progress - "
                    f"processed={self.processed_count}, published={self.published_count}, "
                    f"dropped={self.dropped_count}, guarded={self.guarded_count}, "
                    f"open_positions={len(self.positions)}"
                )
        except Exception as exc:
            self.dropped_count += 1
            self.logger.error(f"Decision event processing error: {exc}")
            self.logger.exception(exc)

    async def _apply_decision(
        self,
        symbol: str,
        decision_ts: int,
        decision_origin_ts: int,
        action: int,
        holding_bars: int,
        payload: Dict[str, Any],
        source_topic: str,
    ):
        position = self.positions.get(symbol)

        # EXIT intent (rule-based "EXIT" signal or an explicit exit flag): close the open
        # position and DO NOT open a new one. Different from NO_ACTION; takes priority even with action==0.
        if self._resolve_exit_intent(payload):
            if position is not None:
                closed = await self._close_position(
                    symbol=symbol,
                    close_ts_ms=decision_ts,
                    reason_code="signal_exit",
                    source_topic=source_topic,
                    allow_stale=False,
                )
                if not closed:
                    self.dropped_count += 1
            else:
                await self._publish_position_snapshot(
                    symbol=symbol,
                    ts_ms=decision_ts,
                    reason_code="exit_no_position",
                    operational_guard=False,
                    guard_reason=None,
                    source_topic=source_topic,
                )
            return

        if action == 0:
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code="no_trade_signal",
                operational_guard=False,
                guard_reason=None,
                source_topic=source_topic,
            )
            return

        target_side = 1 if action > 0 else -1

        if position is None:
            opened = await self._open_position(
                symbol=symbol,
                side=target_side,
                decision_ts=decision_ts,
                decision_origin_ts=decision_origin_ts,
                holding_bars=holding_bars,
                payload=payload,
                source_topic=source_topic,
                open_reason_code="trade_signal_open",
            )
            if not opened:
                self.dropped_count += 1
            return

        if position.side == target_side:
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code="same_side_signal_hold",
                operational_guard=False,
                guard_reason=None,
                source_topic=source_topic,
            )
            return

        closed = await self._close_position(
            symbol=symbol,
            close_ts_ms=decision_ts,
            reason_code="flip_close",
            source_topic=source_topic,
            allow_stale=False,
        )
        if not closed:
            self.dropped_count += 1
            return

        opened = await self._open_position(
            symbol=symbol,
            side=target_side,
            decision_ts=decision_ts,
            decision_origin_ts=decision_origin_ts,
            holding_bars=holding_bars,
            payload=payload,
            source_topic=source_topic,
            open_reason_code="flip_open",
        )
        if not opened:
            self.dropped_count += 1

    def _resolve_barrier_exit(
        self,
        position: OpenPosition,
        upto_ts_ms: int,
    ) -> Optional[Tuple[str, int, float]]:
        """Scans the hold window [entry_ts, exit_ts) while the TP/SL barrier mode is on
        (entry bar included, exit bar excluded; exit = min(planned_exit, upto)). Returns the
        first barrier touched as (hit_type, hit_ts, barrier_price). The logic is identical
        to label_builder._build_tp_sl."""
        if self.tp_sl is None:
            return None

        quote_index = self.quote_index_by_symbol.get(position.symbol)
        if quote_index is None and len(self.quote_index_by_symbol) == 1:
            quote_index = next(iter(self.quote_index_by_symbol.values()))
        if quote_index is None:
            return None

        entry = float(position.entry_price)
        if (not math.isfinite(entry)) or entry <= 0.0:
            return None

        tp_value = float(self.tp_sl["tp_value"])
        sl_value = float(self.tp_sl["sl_value"])
        tie_break = str(self.tp_sl["tie_break_policy"])

        if position.side > 0:
            tp_price = entry * (1.0 + tp_value)
            sl_price = entry * (1.0 - sl_value)
        else:
            tp_price = entry * (1.0 - tp_value)
            sl_price = entry * (1.0 + sl_value)

        window_end = min(int(position.planned_exit_ts), int(upto_ts_ms))
        for bar_ts, high, low in quote_index.iter_bars(int(position.entry_ts), window_end):
            if high <= 0.0 or low <= 0.0:
                continue
            if position.side > 0:
                tp_hit = high >= tp_price
                sl_hit = low <= sl_price
            else:
                tp_hit = low <= tp_price
                sl_hit = high >= sl_price

            if tp_hit and sl_hit:
                # Both were touched within the same 1m bar: tie_break. Execution uses the
                # conservative assumption SL (every policy except optimistic_tp_wins -> SL).
                if tie_break == "optimistic_tp_wins":
                    return ("tp_first", int(bar_ts), float(tp_price))
                return ("sl_first", int(bar_ts), float(sl_price))
            if tp_hit:
                return ("tp_first", int(bar_ts), float(tp_price))
            if sl_hit:
                return ("sl_first", int(bar_ts), float(sl_price))
        return None

    async def _process_due_exits(self, symbol: str, upto_ts_ms: int):
        position = self.positions.get(symbol)
        if position is None:
            return

        # TP/SL barrier mode: if a barrier was touched before planned_exit, close there.
        barrier = self._resolve_barrier_exit(position, upto_ts_ms)
        if barrier is not None:
            hit_type, hit_ts, barrier_price = barrier
            reason_code = "tp_barrier_exit" if hit_type == "tp_first" else "sl_barrier_exit"
            await self._close_position(
                symbol=symbol,
                close_ts_ms=int(hit_ts),
                reason_code=reason_code,
                source_topic=self.input_topic,
                allow_stale=False,
                override_exit_price=float(barrier_price),
            )
            return

        if position.planned_exit_ts > upto_ts_ms:
            return

        closed = await self._close_position(
            symbol=symbol,
            close_ts_ms=position.planned_exit_ts,
            reason_code="planned_exit",
            source_topic=self.input_topic,
            allow_stale=False,
        )
        if closed:
            return

        # If there is no close at the planned exit timestamp, retry at the current decision ts.
        position = self.positions.get(symbol)
        if position is None:
            return
        if upto_ts_ms > position.planned_exit_ts:
            await self._close_position(
                symbol=symbol,
                close_ts_ms=upto_ts_ms,
                reason_code="planned_exit_delayed",
                source_topic=self.input_topic,
                allow_stale=False,
            )

    async def _open_position(
        self,
        symbol: str,
        side: int,
        decision_ts: int,
        decision_origin_ts: int,
        holding_bars: int,
        payload: Dict[str, Any],
        source_topic: str,
        open_reason_code: str,
    ) -> bool:
        # Ruin guard: equity <= 0 (a single bad trade can wipe the balance with leverage) ->
        # no new position can be opened. Since sizing scales from equity, opening is impossible.
        if self.wallet is not None and not self.wallet.can_open():
            self._record_guard("operational_guard_ruin")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code=open_reason_code,
                operational_guard=True,
                guard_reason="operational_guard_ruin",
                source_topic=source_topic,
            )
            return False

        quote, quote_age_ms = self._lookup_quote(symbol=symbol, ts_ms=decision_ts)
        if quote is None:
            self._record_guard("operational_guard_quote_missing")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code=open_reason_code,
                operational_guard=True,
                guard_reason="operational_guard_quote_missing",
                source_topic=source_topic,
            )
            return False

        # Staleness gate: fill only if the execution bar ITSELF exists.
        # quote_age_ms>0 => that bar is missing and lookup_le returned an older bar => stale price, no entry.
        if quote_age_ms > 0:
            self._record_guard("operational_guard_book_stale")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code=open_reason_code,
                operational_guard=True,
                guard_reason="operational_guard_book_stale",
                source_topic=source_topic,
            )
            return False

        entry_order_side = "buy" if side > 0 else "sell"
        # In fixed-fee mode the fill price does not depend on qty (top-of-book/open); qty
        # is derived from the wallet notional after the price is determined.
        entry_price, _entry_slippage_bps = self._simulate_market_fill(
            quote=quote,
            order_side=entry_order_side,
            qty=1.0,
            prefer_open=True,
        )
        if (not math.isfinite(entry_price)) or entry_price <= 0.0:
            self._record_guard("operational_guard_quote_invalid")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code=open_reason_code,
                operational_guard=True,
                guard_reason="operational_guard_quote_invalid",
                source_topic=source_topic,
            )
            return False

        # Balance-based sizing: notional = equity_fraction * equity * leverage.
        entry_notional = float(self.wallet.notional_for_entry()) if self.wallet is not None else 0.0
        if entry_notional <= 0.0:
            self._record_guard("operational_guard_insufficient_balance")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=decision_ts,
                reason_code=open_reason_code,
                operational_guard=True,
                guard_reason="operational_guard_insufficient_balance",
                source_topic=source_topic,
            )
            return False
        position_qty = float(entry_notional / entry_price)

        planned_exit_ts = int(decision_ts + (holding_bars * self.bar_interval_ms))
        model_id = self._as_optional_str(payload.get("model_id"))
        source_mode = self._as_optional_str(payload.get("source_mode", payload.get("mode")))
        est_cost_bps_at_entry = self._as_float(payload.get("est_cost_bps"), default=0.0)
        decision_fee_bps_at_entry = self._as_float(payload.get("fee_bps"), default=0.0)
        decision_spread_bps_at_entry = self._as_float(payload.get("spread_bps"), default=0.0)
        decision_slippage_bps_at_entry = self._as_float(payload.get("slippage_bps"), default=0.0)

        trade_id = self._next_trade_id(symbol=symbol, ts_ms=decision_ts)
        position = OpenPosition(
            trade_id=trade_id,
            symbol=symbol,
            side=int(1 if side > 0 else -1),
            qty=float(position_qty),
            entry_ts=int(decision_ts),
            entry_price=float(entry_price),
            entry_bid_px=float(quote.best_bid_px),
            entry_ask_px=float(quote.best_ask_px),
            entry_notional=float(entry_notional),
            leverage=float(self.leverage),
            planned_exit_ts=int(planned_exit_ts),
            holding_bars=int(holding_bars),
            est_cost_bps_at_entry=float(est_cost_bps_at_entry),
            decision_fee_bps_at_entry=float(decision_fee_bps_at_entry),
            decision_spread_bps_at_entry=float(decision_spread_bps_at_entry),
            decision_slippage_bps_at_entry=float(decision_slippage_bps_at_entry),
            decision_timestamp=int(decision_origin_ts),
            model_id=model_id,
            source_mode=source_mode,
            source_topic=source_topic,
            entry_reason_code=open_reason_code,
        )
        self.positions[symbol] = position

        fill_payload = self._build_fill_payload(
            position=position,
            quote=quote,
            quote_age_ms=quote_age_ms,
            fill_ts_ms=decision_ts,
            event_type="entry",
            order_side=entry_order_side,
            fill_price=entry_price,
            slippage_bps=0.0,
            reason_code=open_reason_code,
            source_topic=source_topic,
        )
        await self._publish_fill(fill_payload)

        await self._publish_position_snapshot(
            symbol=symbol,
            ts_ms=decision_ts,
            reason_code=open_reason_code,
            operational_guard=False,
            guard_reason=None,
            source_topic=source_topic,
        )
        return True

    async def _close_position(
        self,
        symbol: str,
        close_ts_ms: int,
        reason_code: str,
        source_topic: str,
        allow_stale: bool,
        override_exit_price: Optional[float] = None,
    ) -> bool:
        position = self.positions.get(symbol)
        if position is None:
            return False

        quote, quote_age_ms = self._lookup_quote(symbol=symbol, ts_ms=close_ts_ms)
        if quote is None:
            self._record_guard("operational_guard_quote_missing")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=close_ts_ms,
                reason_code=reason_code,
                operational_guard=True,
                guard_reason="operational_guard_quote_missing",
                source_topic=source_topic,
            )
            return False

        # Staleness gate (exit): unless allow_stale, exit only if the execution bar
        # ITSELF exists. Exiting at a stale (old bar) price is not accepted.
        if (not allow_stale) and quote_age_ms > 0:
            self._record_guard("operational_guard_book_stale")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=close_ts_ms,
                reason_code=reason_code,
                operational_guard=True,
                guard_reason="operational_guard_book_stale",
                source_topic=source_topic,
            )
            return False

        exit_order_side = "sell" if position.side > 0 else "buy"
        # For TP/SL barrier exits the fill price = the computed barrier price
        # (override). Otherwise a top-of-book market fill is simulated.
        if override_exit_price is not None:
            exit_price = float(override_exit_price)
        else:
            # Exit without look-ahead: timeout/signal/flip exits fill at the execution bar's
            # open (symmetric with entries). Barrier exits use the override price.
            exit_price, _exit_slippage_bps = self._simulate_market_fill(
                quote=quote,
                order_side=exit_order_side,
                qty=float(position.qty),
                prefer_open=True,
            )
        if (not math.isfinite(exit_price)) or exit_price <= 0.0:
            self._record_guard("operational_guard_quote_invalid")
            await self._publish_position_snapshot(
                symbol=symbol,
                ts_ms=close_ts_ms,
                reason_code=reason_code,
                operational_guard=True,
                guard_reason="operational_guard_quote_invalid",
                source_topic=source_topic,
            )
            return False

        exit_fill_payload = self._build_fill_payload(
            position=position,
            quote=quote,
            quote_age_ms=quote_age_ms,
            fill_ts_ms=close_ts_ms,
            event_type="exit",
            order_side=exit_order_side,
            fill_price=exit_price,
            slippage_bps=0.0,
            reason_code=reason_code,
            source_topic=source_topic,
        )
        await self._publish_fill(exit_fill_payload)

        # PnL reference = the real entry fill (next bar open). There is no spread in fixed-fee
        # mode; use the fill price instead of entry_bid/ask (close) so PnL is consistent with the open fill.
        entry_mid_px = float(position.entry_price)
        # PnL reference = the real exit fill (barrier price or execution bar open).
        exit_mid_px = float(exit_price)
        if entry_mid_px > 0.0 and exit_mid_px > 0.0:
            gross_return_bps = float(position.side * math.log((exit_mid_px + EPS) / (entry_mid_px + EPS)) * 10_000.0)
        else:
            # Fallback: if mid prices are invalid, use the fill-path based gross and continue the close.
            gross_return_bps = float(
                position.side * math.log((exit_price + EPS) / (position.entry_price + EPS)) * 10_000.0
            )
            entry_mid_px = float("nan")
            exit_mid_px = float("nan")
        fee_paid_bps = float(position.decision_fee_bps_at_entry)
        spread_bps = float(position.decision_spread_bps_at_entry)
        slippage_bps = float(position.decision_slippage_bps_at_entry)
        if (not math.isfinite(spread_bps)) or spread_bps < 0.0:
            spread_bps = 0.0
        if (not math.isfinite(slippage_bps)) or slippage_bps < 0.0:
            slippage_bps = 0.0
        # Cost = the 3 fixed components given by the user: fee (commission) + spread + slippage.
        realized_cost_bps = float(fee_paid_bps + spread_bps + slippage_bps)
        realized_net_bps = float(gross_return_bps - realized_cost_bps)
        cost_error_bps = float(realized_cost_bps - position.est_cost_bps_at_entry)
        holding_ms_realized = int(max(0, close_ts_ms - position.entry_ts))

        # Wallet accounting: per-trade bps does NOT change; quote PnL = (bps/10000)*entry_notional.
        # cash/equity/drawdown are updated in the wallet, and the ruin guard may trigger here.
        if self.wallet is not None:
            wallet_close = self.wallet.record_close(
                gross_return_bps=gross_return_bps,
                realized_cost_bps=realized_cost_bps,
                entry_notional=float(position.entry_notional),
                ts_ms=int(close_ts_ms),
            )
        else:
            wallet_close = {
                "entry_notional_quote": float(position.entry_notional),
                "gross_pnl_quote": 0.0,
                "fees_quote": 0.0,
                "realized_pnl_quote": 0.0,
                "equity_before": 0.0,
                "equity_after": 0.0,
                "return_on_equity_pct": 0.0,
                "exposure_pct": 0.0,
                "leverage": float(position.leverage),
            }

        trade_payload = {
            "data_type": "paperbroker_trade_closed",
            "service": "paperbroker",
            "session_id": self.session_id,
            "trade_id": position.trade_id,
            "symbol": position.symbol,
            "position_side": "long" if position.side > 0 else "short",
            "qty": float(position.qty),
            "entry_ts": int(position.entry_ts),
            "exit_ts": int(close_ts_ms),
            "planned_exit_ts": int(position.planned_exit_ts),
            "holding_bars": int(position.holding_bars),
            "holding_ms_realized": int(holding_ms_realized),
            "entry_fill_price": float(position.entry_price),
            "exit_fill_price": float(exit_price),
            "entry_mid_price": float(entry_mid_px),
            "exit_mid_price": float(exit_mid_px),
            "gross_return_bps": float(gross_return_bps),
            "fee_paid_bps": float(fee_paid_bps),
            "spread_bps": float(spread_bps),
            "slippage_bps": float(slippage_bps),
            "realized_cost_bps": float(realized_cost_bps),
            "realized_net_bps": float(realized_net_bps),
            "est_cost_bps_at_entry": float(position.est_cost_bps_at_entry),
            "decision_fee_bps_at_entry": float(position.decision_fee_bps_at_entry),
            "decision_spread_bps_at_entry": float(position.decision_spread_bps_at_entry),
            "decision_slippage_bps_at_entry": float(position.decision_slippage_bps_at_entry),
            "cost_error_bps": float(cost_error_bps),
            # --- Wallet (balance) fields ---
            "entry_notional_quote": float(wallet_close["entry_notional_quote"]),
            "leverage": float(wallet_close["leverage"]),
            "gross_pnl_quote": float(wallet_close["gross_pnl_quote"]),
            "fees_quote": float(wallet_close["fees_quote"]),
            "realized_pnl_quote": float(wallet_close["realized_pnl_quote"]),
            "equity_before": float(wallet_close["equity_before"]),
            "equity_after": float(wallet_close["equity_after"]),
            "return_on_equity_pct": float(wallet_close["return_on_equity_pct"]),
            "exposure_pct": float(wallet_close["exposure_pct"]),
            "entry_reason_code": position.entry_reason_code,
            "close_reason_code": reason_code,
            "model_id": position.model_id,
            "source_mode": position.source_mode,
            "source_topic": position.source_topic,
        }
        await self._publish_trade_closed(trade_payload)
        self._update_performance_from_trade(trade_payload)

        del self.positions[symbol]

        await self._publish_position_snapshot(
            symbol=symbol,
            ts_ms=close_ts_ms,
            reason_code=reason_code,
            operational_guard=False,
            guard_reason=None,
            source_topic=source_topic,
        )
        return True

    async def _close_all_open_positions_on_stop(self):
        symbols = list(self.positions.keys())
        for symbol in symbols:
            # The whole window is known at session end; first resolve the TP/SL barrier
            # (up to planned_exit) and close there if it was touched.
            position = self.positions.get(symbol)
            if position is not None:
                barrier = self._resolve_barrier_exit(position, int(position.planned_exit_ts))
                if barrier is not None:
                    hit_type, hit_ts, barrier_price = barrier
                    reason_code = "tp_barrier_exit" if hit_type == "tp_first" else "sl_barrier_exit"
                    await self._close_position(
                        symbol=symbol,
                        close_ts_ms=int(hit_ts),
                        reason_code=reason_code,
                        source_topic=self.input_topic,
                        allow_stale=True,
                        override_exit_price=float(barrier_price),
                    )
                    continue

            position = self.positions.get(symbol)
            if position is None:
                continue
            quote_index = self.quote_index_by_symbol.get(symbol)
            if quote_index is None and len(self.quote_index_by_symbol) == 1:
                quote_index = next(iter(self.quote_index_by_symbol.values()))
            last_quote = quote_index.last() if quote_index is not None else None
            if last_quote is None:
                self.logger.warning(f"Session stop skipped - no last quote: {symbol}")
                del self.positions[symbol]
                continue
            if int(position.planned_exit_ts) <= int(last_quote.ts_ms):
                # The timeout window exists in the data -> a real timeout exit (close_ts > entry_ts guaranteed).
                await self._close_position(
                    symbol=symbol,
                    close_ts_ms=int(position.planned_exit_ts),
                    reason_code="session_end_planned_exit",
                    source_topic=self.input_topic,
                    allow_stale=True,
                )
            else:
                # Indeterminate: the barrier was not touched and planned_exit is outside the data -> the result is unknown.
                # Drop the position instead of inventing a result (force-closing at the last bar); degenerate/
                # exit<entry trades are never produced.
                self.logger.warning(
                    "Stop: position dropped - result undetermined (planned_exit outside the data): "
                    f"{symbol} entry_ts={int(position.entry_ts)} "
                    f"planned_exit={int(position.planned_exit_ts)} last={int(last_quote.ts_ms)}"
                )
                del self.positions[symbol]

    def _build_fill_payload(
        self,
        position: OpenPosition,
        quote: QuoteRow,
        quote_age_ms: int,
        fill_ts_ms: int,
        event_type: str,
        order_side: str,
        fill_price: float,
        slippage_bps: float,
        reason_code: str,
        source_topic: str,
    ) -> Dict[str, Any]:
        return {
            "data_type": "paperbroker_fill",
            "service": "paperbroker",
            "session_id": self.session_id,
            "fill_id": self._next_fill_id(),
            "trade_id": position.trade_id,
            "symbol": position.symbol,
            "timestamp": int(fill_ts_ms),
            "event_type": event_type,
            "order_side": order_side,
            "position_side": "long" if position.side > 0 else "short",
            "qty": float(position.qty),
            "fill_price": float(fill_price),
            "slippage_bps": float(slippage_bps),
            "best_bid_px": float(quote.best_bid_px),
            "best_bid_qty": float(quote.best_bid_qty),
            "best_ask_px": float(quote.best_ask_px),
            "best_ask_qty": float(quote.best_ask_qty),
            "spread_bps": float(quote.spread_bps),
            "quote_ts": int(quote.ts_ms),
            "quote_age_ms": int(quote_age_ms),
            "reason_code": reason_code,
            "decision_timestamp": int(position.decision_timestamp),
            "source_topic": source_topic,
        }

    async def _publish_fill(self, payload: Dict[str, Any]):
        self.fills_records.append(dict(payload))
        self.published_count += 1

    async def _publish_trade_closed(self, payload: Dict[str, Any]):
        self.trades_closed_records.append(dict(payload))
        self.published_count += 1

    def _record_guard(self, guard_reason: str):
        self.guarded_count += 1
        reason = str(guard_reason or "").strip().lower()
        if reason == "operational_guard_book_stale":
            self.stale_guard_count += 1
        elif reason == "operational_guard_quote_missing":
            self.missing_quote_count += 1
        elif reason == "operational_guard_quote_invalid":
            self.insufficient_quote_count += 1
        elif reason == "operational_guard_ruin":
            self.ruin_guard_count += 1
        elif reason == "operational_guard_insufficient_balance":
            self.insufficient_balance_guard_count += 1
        else:
            self.invalid_fill_guard_count += 1

    def _update_performance_from_trade(self, trade_payload: Dict[str, Any]):
        if not isinstance(trade_payload, dict):
            return

        gross_bps = self._as_float(trade_payload.get("gross_return_bps"), default=0.0)
        net_bps = self._as_float(trade_payload.get("realized_net_bps"), default=0.0)
        hold_ms = max(0.0, self._as_float(trade_payload.get("holding_ms_realized"), default=0.0))
        side = str(trade_payload.get("position_side", "")).strip().lower()
        close_reason = str(trade_payload.get("close_reason_code", "")).strip().lower()
        # Quote PnL now comes from the wallet authority (written to trade_payload by record_close).
        gross_pnl_quote = self._as_float(trade_payload.get("gross_pnl_quote"), default=0.0)
        net_pnl_quote = self._as_float(trade_payload.get("realized_pnl_quote"), default=0.0)

        self.total_trades += 1
        if net_bps > 0.0:
            self.win_trades += 1
            self.win_bps_sum += float(net_bps)
            self.current_win_streak += 1
            self.current_loss_streak = 0
            if self.current_win_streak > self.max_win_streak:
                self.max_win_streak = self.current_win_streak
        elif net_bps < 0.0:
            self.loss_trades += 1
            self.loss_bps_sum += float(net_bps)
            self.current_loss_streak += 1
            self.current_win_streak = 0
            if self.current_loss_streak > self.max_loss_streak:
                self.max_loss_streak = self.current_loss_streak
        else:
            self.flat_trades += 1
            self.current_win_streak = 0
            self.current_loss_streak = 0

        if self.best_trade_bps is None or net_bps > self.best_trade_bps:
            self.best_trade_bps = float(net_bps)
        if self.worst_trade_bps is None or net_bps < self.worst_trade_bps:
            self.worst_trade_bps = float(net_bps)

        self.holding_ms_sum += float(hold_ms)
        entry_ts_ms = self._as_float(trade_payload.get("entry_ts"), default=float("nan"))
        exit_ts_ms = self._as_float(trade_payload.get("exit_ts"), default=float("nan"))
        if math.isfinite(entry_ts_ms) and (self.first_entry_ts_ms is None or entry_ts_ms < self.first_entry_ts_ms):
            self.first_entry_ts_ms = float(entry_ts_ms)
        if math.isfinite(exit_ts_ms) and (self.last_exit_ts_ms is None or exit_ts_ms > self.last_exit_ts_ms):
            self.last_exit_ts_ms = float(exit_ts_ms)

        if side == "long":
            self.long_trades += 1
        elif side == "short":
            self.short_trades += 1

        if close_reason == "flip_close":
            self.flip_count += 1

        self.gross_bps_sum += float(gross_bps)
        self.net_bps_sum += float(net_bps)
        self.cumulative_net_bps += float(net_bps)
        if self.cumulative_net_bps > self.peak_cumulative_net_bps:
            self.peak_cumulative_net_bps = float(self.cumulative_net_bps)
        dd_bps = float(self.peak_cumulative_net_bps - self.cumulative_net_bps)
        if dd_bps > self.max_drawdown_bps:
            self.max_drawdown_bps = dd_bps

        self.gross_pnl_quote_sum += float(gross_pnl_quote)
        self.net_pnl_quote_sum += float(net_pnl_quote)
        self.cumulative_net_pnl_quote += float(net_pnl_quote)
        if self.cumulative_net_pnl_quote > self.peak_cumulative_net_pnl_quote:
            self.peak_cumulative_net_pnl_quote = float(self.cumulative_net_pnl_quote)
        dd_quote = float(self.peak_cumulative_net_pnl_quote - self.cumulative_net_pnl_quote)
        if dd_quote > self.max_drawdown_quote:
            self.max_drawdown_quote = dd_quote
        self.hold_minutes_sum += float(hold_ms / 60_000.0)
        self.hold_minutes_count += 1

        self.net_return_count += 1
        delta = float(net_bps - self.net_return_mean)
        self.net_return_mean += float(delta / max(1, self.net_return_count))
        delta2 = float(net_bps - self.net_return_mean)
        self.net_return_m2 += float(delta * delta2)

        downside = min(0.0, float(net_bps))
        self.downside_sq_sum += float(downside * downside)

        metrics = self._compute_performance_metrics()
        self.logger.info(
            "PaperBroker perf update - "
            f"trades={metrics['total_trades']}, win_rate={metrics['win_rate']:.4f}, "
            f"cum_net_bps={metrics['cumulative_net_bps']:.4f}, "
            f"max_drawdown_bps={metrics['max_drawdown_bps']:.4f}, "
            f"sharpe={metrics['sharpe']}, sortino={metrics['sortino']}"
        )

    def _compute_performance_metrics(self) -> Dict[str, Any]:
        n = int(self.total_trades)
        avg_gross_bps = float(self.gross_bps_sum / n) if n > 0 else 0.0
        avg_net_bps = float(self.net_bps_sum / n) if n > 0 else 0.0
        win_rate = float(self.win_trades / n) if n > 0 else 0.0
        avg_hold_minutes = float(self.hold_minutes_sum / self.hold_minutes_count) if self.hold_minutes_count > 0 else 0.0

        sharpe_val, sortino_val = self._compute_sharpe_sortino()
        sharpe = float(sharpe_val) if sharpe_val is not None else None
        sortino = float(sortino_val) if sortino_val is not None else None

        avg_win_bps = float(self.win_bps_sum / self.win_trades) if self.win_trades > 0 else 0.0
        avg_loss_bps = float(self.loss_bps_sum / self.loss_trades) if self.loss_trades > 0 else 0.0
        profit_factor = float(self.win_bps_sum / abs(self.loss_bps_sum)) if self.loss_bps_sum < 0.0 else None
        payoff_ratio = float(avg_win_bps / abs(avg_loss_bps)) if avg_loss_bps < 0.0 else None
        calmar = float(self.cumulative_net_bps / self.max_drawdown_bps) if self.max_drawdown_bps > 0.0 else None
        span_ms = (
            float(self.last_exit_ts_ms - self.first_entry_ts_ms)
            if (self.first_entry_ts_ms is not None and self.last_exit_ts_ms is not None and self.last_exit_ts_ms > self.first_entry_ts_ms)
            else 0.0
        )
        exposure_pct = float(self.holding_ms_sum / span_ms * 100.0) if span_ms > 0.0 else None

        return {
            "total_trades": int(self.total_trades),
            "win_trades": int(self.win_trades),
            "loss_trades": int(self.loss_trades),
            "flat_trades": int(self.flat_trades),
            "win_rate": float(win_rate),
            "win_rate_pct": float(win_rate * 100.0),
            "sharpe": sharpe,
            "sortino": sortino,
            "avg_gross_bps": float(avg_gross_bps),
            "avg_net_bps": float(avg_net_bps),
            "expectancy_bps": float(avg_net_bps),
            "avg_win_bps": float(avg_win_bps),
            "avg_loss_bps": float(avg_loss_bps),
            "profit_factor": profit_factor,
            "payoff_ratio": payoff_ratio,
            "calmar": calmar,
            "best_trade_bps": self.best_trade_bps,
            "worst_trade_bps": self.worst_trade_bps,
            "max_consecutive_wins": int(self.max_win_streak),
            "max_consecutive_losses": int(self.max_loss_streak),
            "exposure_pct": exposure_pct,
            "cumulative_net_bps": float(self.cumulative_net_bps),
            # Quote PnL/drawdown from the wallet authority (compounding-consistent).
            "gross_pnl_quote": float(self.wallet.gross_pnl_quote) if self.wallet is not None else float(self.gross_pnl_quote_sum),
            "net_pnl_quote": float(self.wallet.realized_pnl_quote) if self.wallet is not None else float(self.net_pnl_quote_sum),
            "max_drawdown_bps": float(self.max_drawdown_bps),
            "max_drawdown_quote": float(self.wallet.max_drawdown_quote) if self.wallet is not None else float(self.max_drawdown_quote),
            "avg_hold_minutes": float(avg_hold_minutes),
            "long_trades": int(self.long_trades),
            "short_trades": int(self.short_trades),
            "long_ratio": float(self.long_trades / n) if n > 0 else 0.0,
            "short_ratio": float(self.short_trades / n) if n > 0 else 0.0,
            "flip_count": int(self.flip_count),
            "stale_guard_count": int(self.stale_guard_count),
            "missing_quote_count": int(self.missing_quote_count),
            "insufficient_quote_count": int(self.insufficient_quote_count),
            "invalid_fill_guard_count": int(self.invalid_fill_guard_count),
            "ruin_guard_count": int(self.ruin_guard_count),
            "insufficient_balance_guard_count": int(self.insufficient_balance_guard_count),
        }

    def _compute_sharpe_sortino(self) -> Tuple[Optional[float], Optional[float]]:
        n = int(self.net_return_count)
        if n <= 0:
            return None, None

        mean = float(self.net_return_mean)
        sharpe: Optional[float] = None
        if n >= 2:
            variance = float(self.net_return_m2 / max(1, (n - 1)))
            if variance > EPS:
                std = math.sqrt(variance)
                if std > EPS:
                    sharpe = float(mean / std)

        downside_var = float(self.downside_sq_sum / n)
        sortino: Optional[float] = None
        if downside_var > EPS:
            downside_std = math.sqrt(downside_var)
            if downside_std > EPS:
                sortino = float(mean / downside_std)

        return sharpe, sortino

    async def _publish_position_snapshot(
        self,
        symbol: str,
        ts_ms: int,
        reason_code: str,
        operational_guard: bool,
        guard_reason: Optional[str],
        source_topic: str,
    ):
        position = self.positions.get(symbol)
        quote, quote_age_ms = self._lookup_quote(symbol=symbol, ts_ms=ts_ms)

        if position is None:
            payload = {
                "data_type": "paperbroker_position",
                "service": "paperbroker",
                "session_id": self.session_id,
                "symbol": symbol,
                "timestamp": int(ts_ms),
                "has_position": False,
                "position_side": "flat",
                "reason_code": reason_code,
                "operational_guard": bool(operational_guard),
                "operational_guard_reason": guard_reason,
                "source_topic": source_topic,
            }
        else:
            mark_px = quote.mid_px if quote is not None and quote.mid_px > 0 else position.entry_price
            unrealized_bps = float(position.side * math.log((mark_px + EPS) / (position.entry_price + EPS)) * 10_000.0)
            payload = {
                "data_type": "paperbroker_position",
                "service": "paperbroker",
                "session_id": self.session_id,
                "symbol": symbol,
                "timestamp": int(ts_ms),
                "has_position": True,
                "trade_id": position.trade_id,
                "position_side": "long" if position.side > 0 else "short",
                "qty": float(position.qty),
                "entry_ts": int(position.entry_ts),
                "entry_fill_price": float(position.entry_price),
                "planned_exit_ts": int(position.planned_exit_ts),
                "holding_bars": int(position.holding_bars),
                "holding_ms_elapsed": int(max(0, ts_ms - position.entry_ts)),
                "mark_price": float(mark_px),
                "unrealized_bps": float(unrealized_bps),
                "quote_ts": int(quote.ts_ms) if quote is not None else None,
                "quote_age_ms": int(quote_age_ms) if quote is not None else None,
                "reason_code": reason_code,
                "operational_guard": bool(operational_guard),
                "operational_guard_reason": guard_reason,
                "source_topic": source_topic,
            }

        self.positions_records.append(dict(payload))
        self.published_count += 1

    def _lookup_quote(self, symbol: str, ts_ms: int) -> Tuple[Optional[QuoteRow], int]:
        quote_index = self.quote_index_by_symbol.get(symbol)
        if quote_index is None and len(self.quote_index_by_symbol) == 1:
            quote_index = next(iter(self.quote_index_by_symbol.values()))
        if quote_index is None:
            return None, 0

        quote = quote_index.lookup_le(ts_ms)
        if quote is None:
            return None, 0

        age_ms = max(0, int(ts_ms - quote.ts_ms))
        return quote, age_ms

    def _simulate_market_fill(
        self,
        quote: QuoteRow,
        order_side: str,
        qty: float,
        *,
        prefer_open: bool = False,
    ) -> Tuple[float, float]:
        side = str(order_side).lower().strip()
        if side not in ("buy", "sell"):
            raise ValueError(f"Invalid order_side: {order_side}")

        qty_f = float(qty)
        if (not math.isfinite(qty_f)) or qty_f <= 0.0:
            return float("nan"), float("nan")

        # Fixed-fee mode: no spread/slippage modeling, a top-of-book fill is assumed.
        # Entry (prefer_open=True): fill at the execution bar's open (no look-ahead,
        # parity with label entry=open). Otherwise (exit) close (best_bid/ask) is used.
        if prefer_open and math.isfinite(float(quote.open_px)) and float(quote.open_px) > 0.0:
            fill_price = float(quote.open_px)
        else:
            fill_price = float(quote.best_ask_px) if side == "buy" else float(quote.best_bid_px)
        if (not math.isfinite(fill_price)) or fill_price <= 0.0:
            return float("nan"), float("nan")

        return float(fill_price), 0.0

    def _load_replay_data(self):
        if not self.replay_data_dir.exists() or not self.replay_data_dir.is_dir():
            raise ValueError(f"Replay data directory not found: {self.replay_data_dir}")

        # Replay data = the symbol-specific 1m klines OHLCV directory. Since data_dir is already
        # scoped to symbol+source+tf, every daily parquet inside is a candidate;
        # they are only filtered by the backtest date range.
        all_parquets = [p for p in self.replay_data_dir.rglob("*.parquet") if p.is_file()]
        if not all_parquets:
            raise ValueError(
                f"No klines data: {self.replay_data_dir}. "
                "Download it first with tools/source_precompute_orchestrator.py --pipeline klines."
            )

        candidates = sorted(set(all_parquets), key=lambda x: str(x))
        klines_files = self._select_files_by_date_range(candidates)
        if not klines_files:
            raise ValueError(
                "No klines parquet found for the given start_ts-end_ts range. "
                f"start_ts={self.start_ts}, end_ts={self.end_ts}, root={self.replay_data_dir}"
            )

        quote_frames: List[pd.DataFrame] = []
        total_rows = 0
        for path in klines_files:
            try:
                raw_df = self._read_klines_parquet_minimal(path)
            except Exception as exc:
                self.logger.warning(f"Could not read the klines parquet, skipped: {path} ({exc})")
                continue

            try:
                normalized = self._normalize_klines_dataframe(raw_df)
            except Exception as exc:
                self.logger.warning(f"Could not normalize the klines parquet, skipped: {path} ({exc})")
                continue

            if self.start_ts is not None:
                normalized = normalized[normalized["timestamp"] >= int(self.start_ts)].copy()
            if self.end_ts is not None:
                normalized = normalized[normalized["timestamp"] <= int(self.end_ts)].copy()

            if normalized.empty:
                continue

            quote_frames.append(normalized)
            total_rows += int(len(normalized))

        if not quote_frames:
            raise ValueError(
                "Klines parquet files were loaded but no usable rows remained after normalization. "
                "Check that the columns contain timestamp/symbol/price."
            )

        quote_df = pd.concat(quote_frames, ignore_index=True)
        quote_df = quote_df.sort_values(["symbol", "timestamp"]).drop_duplicates(
            subset=["symbol", "timestamp"],
            keep="last",
        )

        self.quote_index_by_symbol = {}
        for symbol, group in quote_df.groupby("symbol", sort=True):
            if group.empty:
                continue
            self.quote_index_by_symbol[symbol] = SymbolQuoteIndex(group)

        if not self.quote_index_by_symbol:
            raise ValueError("Could not build the quote index (klines)")

        # Clean cutover: replaying the wrong symbol is impossible. If the run symbol has no
        # data, fail clearly instead of silently switching to another symbol.
        if self.default_symbol not in self.quote_index_by_symbol:
            raise ValueError(
                f"No klines data for the run symbol: symbol={self.default_symbol}, "
                f"found={sorted(self.quote_index_by_symbol.keys())}, root={self.replay_data_dir}"
            )

        self.replay_dataset_paths["klines"] = (
            str(klines_files[0].resolve())
            if len(klines_files) == 1
            else f"{len(klines_files)} files under {self.replay_data_dir.resolve()}"
        )
        self.replay_dataset_rows["klines"] = int(total_rows)
        self.fee_schedule_by_symbol = {}
        self.replay_dataset_paths["fee_schedule"] = None
        self.replay_dataset_rows["fee_schedule"] = 0

        # report the klines sources in the trade statistics.
        trade_path = klines_files[0] if len(klines_files) == 1 else None
        markprice_path = self._find_parquet_file(["markprice", "mark_price", "premiumindex"], required=False)
        funding_path = self._find_parquet_file(["funding"], required=False)

        self.replay_dataset_paths["trade"] = (
            str(trade_path.resolve())
            if trade_path is not None
            else f"{len(klines_files)} files under {self.replay_data_dir.resolve()}"
        )
        self.replay_dataset_paths["markprice"] = (
            str(markprice_path.resolve()) if markprice_path is not None else None
        )
        self.replay_dataset_paths["funding"] = str(funding_path.resolve()) if funding_path is not None else None

        self.replay_dataset_rows["trade"] = int(total_rows)
        self.replay_dataset_rows["markprice"] = (
            self._parquet_row_count(markprice_path) if markprice_path is not None else 0
        )
        self.replay_dataset_rows["funding"] = (
            self._parquet_row_count(funding_path) if funding_path is not None else 0
        )

        self.logger.info(
            "Replay data loaded - "
            f"start_ts={self.start_ts}, end_ts={self.end_ts}, "
            f"klines_symbols={sorted(self.quote_index_by_symbol.keys())}, "
            f"klines_rows={self.replay_dataset_rows['klines']}, "
            f"fee_rows={self.replay_dataset_rows['fee_schedule']}, "
            f"trade_rows={self.replay_dataset_rows['trade']}, "
            f"markprice_rows={self.replay_dataset_rows['markprice']}, "
            f"funding_rows={self.replay_dataset_rows['funding']}"
        )

    def _read_klines_parquet_minimal(self, path: Path) -> pd.DataFrame:
        selected: Optional[List[str]] = None
        try:
            import pyarrow.parquet as pq

            pf = pq.ParquetFile(path)
            schema_cols = list(pf.schema_arrow.names)
            ts_col = self._pick_column(schema_cols, ["timestamp", "trade_time", "event_time", "T", "E", "ts", "time"])
            symbol_col = self._pick_column(schema_cols, ["symbol", "s", "pair", "instrument"])
            price_col = self._pick_column(schema_cols, ["price", "p", "trade_price", "last_price", "price_close", "close", "c"])
            qty_col = self._pick_column(schema_cols, ["qty", "q", "quantity", "trade_qty", "price_volume", "volume", "v"])
            high_col = self._pick_column(schema_cols, ["price_high", "high", "h"])
            low_col = self._pick_column(schema_cols, ["price_low", "low", "l"])
            open_col = self._pick_column(schema_cols, ["price_open", "open", "o"])

            selected_cols: List[str] = []
            for col in (ts_col, symbol_col, price_col, qty_col, high_col, low_col, open_col):
                if col is not None and col not in selected_cols:
                    selected_cols.append(col)
            selected = selected_cols if selected_cols else None
        except Exception:
            selected = None

        if selected:
            return pd.read_parquet(path, columns=selected)
        return pd.read_parquet(path)

    def _normalize_klines_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame(
                columns=[
                    "timestamp",
                    "symbol",
                    "best_bid_px",
                    "best_bid_qty",
                    "best_ask_px",
                    "best_ask_qty",
                    "spread_bps",
                ]
            )

        ts_col = self._pick_column(df.columns, ["timestamp", "trade_time", "event_time", "T", "E", "ts", "time"])
        if ts_col is None:
            raise ValueError("No timestamp column for klines")

        price_col = self._pick_column(df.columns, ["price", "p", "trade_price", "last_price", "price_close", "close", "c"])
        if price_col is None:
            raise ValueError("No price column for klines")

        symbol_col = self._pick_column(df.columns, ["symbol", "s", "pair", "instrument"])
        qty_col = self._pick_column(df.columns, ["qty", "q", "quantity", "trade_qty", "price_volume", "volume", "v"])
        high_col = self._pick_column(df.columns, ["price_high", "high", "h"])
        low_col = self._pick_column(df.columns, ["price_low", "low", "l"])
        open_col = self._pick_column(df.columns, ["price_open", "open", "o"])

        timestamps = self._coerce_timestamp_ms(df[ts_col])
        prices = pd.to_numeric(df[price_col], errors="coerce")
        # 1m OHLCV high/low (TP/SL barrier scan). Falls back to close when missing.
        highs = pd.to_numeric(df[high_col], errors="coerce") if high_col is not None else prices
        lows = pd.to_numeric(df[low_col], errors="coerce") if low_col is not None else prices
        # 1m OHLCV open (the entry fill happens at the next bar's open). Falls back to close when missing.
        opens = pd.to_numeric(df[open_col], errors="coerce") if open_col is not None else prices

        if symbol_col is not None:
            symbols = df[symbol_col].astype(str).str.upper().str.strip()
            symbols = symbols.replace({"": self.default_symbol, "NAN": self.default_symbol, "NONE": self.default_symbol})
        else:
            symbols = pd.Series([self.default_symbol] * len(df), index=df.index, dtype=object)

        if qty_col is not None:
            qty = pd.to_numeric(df[qty_col], errors="coerce").fillna(0.0).clip(lower=0.0)
        else:
            qty = pd.Series([1.0] * len(df), index=df.index, dtype="float64")

        out = pd.DataFrame(
            {
                "timestamp": pd.to_numeric(timestamps, errors="coerce"),
                "symbol": symbols,
                "best_bid_px": prices,
                "best_ask_px": prices,
                "best_bid_qty": qty,
                "best_ask_qty": qty,
                "high_px": pd.to_numeric(highs, errors="coerce"),
                "low_px": pd.to_numeric(lows, errors="coerce"),
                "open_px": pd.to_numeric(opens, errors="coerce"),
            }
        )

        out = out.replace([np.inf, -np.inf], np.nan)
        out = out.dropna(subset=["timestamp", "symbol", "best_bid_px", "best_ask_px"]).copy()
        out = out[(out["timestamp"] > 0) & (out["timestamp"] < MAX_TS_MS)].copy()
        out = out[(out["best_bid_px"] > 0.0) & (out["best_ask_px"] > 0.0)].copy()
        # Fill invalid high/low/open with close (fallback: high=low=open=close).
        out["high_px"] = out["high_px"].where(out["high_px"] > 0.0, out["best_bid_px"])
        out["low_px"] = out["low_px"].where(out["low_px"] > 0.0, out["best_bid_px"])
        out["open_px"] = out["open_px"].where(out["open_px"] > 0.0, out["best_bid_px"])
        out["spread_bps"] = 0.0

        out["timestamp"] = out["timestamp"].astype("int64")
        out["symbol"] = out["symbol"].astype(str).str.upper().str.strip()
        out = out[out["symbol"] != ""].copy()
        out = out.sort_values(["symbol", "timestamp"]).drop_duplicates(
            subset=["symbol", "timestamp"],
            keep="last",
        )

        return out.reset_index(drop=True)

    def _select_files_by_date_range(self, candidates: List[Path]) -> List[Path]:
        if self.start_ts is None or self.end_ts is None:
            return sorted(set(candidates), key=lambda p: str(p))

        start_date = datetime.fromtimestamp(int(self.start_ts) / 1000.0, tz=timezone.utc).date()
        end_date = datetime.fromtimestamp(int(self.end_ts) / 1000.0, tz=timezone.utc).date()

        selected: List[Path] = []
        for path in candidates:
            day = self._extract_date_from_filename(path.name)
            if day is None:
                continue
            if start_date <= day <= end_date:
                selected.append(path.resolve())

        selected = sorted(set(selected), key=lambda p: str(p))
        return selected

    @staticmethod
    def _extract_date_from_filename(filename: str):
        match = re.search(r"(\d{4}-\d{2}-\d{2})", str(filename))
        if not match:
            return None
        token = match.group(1)
        try:
            return datetime.strptime(token, "%Y-%m-%d").date()
        except Exception:
            return None

    def _load_fee_schedule(self) -> Tuple[Dict[str, List[Tuple[int, int, float]]], Optional[str], int]:
        candidates: List[Path] = []
        for ext in ("*.parquet", "*.csv", "*.json"):
            candidates.extend(
                [
                    p
                    for p in self.replay_data_dir.rglob(ext)
                    if p.is_file() and any(token in str(p).replace("\\", "/").lower() for token in ("fee", "commission"))
                ]
            )

        if not candidates:
            return {}, None, 0

        candidates = sorted(set(candidates), key=lambda p: p.stat().st_mtime, reverse=True)
        path = candidates[0]

        try:
            suffix = path.suffix.lower()
            if suffix == ".parquet":
                df = pd.read_parquet(path)
            elif suffix == ".csv":
                df = pd.read_csv(path)
            else:
                df = pd.read_json(path)
        except Exception as exc:
            self.logger.warning(f"Could not read the fee schedule: {path} ({exc})")
            return {}, str(path.resolve()), 0

        if df is None or df.empty:
            return {}, str(path.resolve()), 0

        symbol_col = self._pick_column(df.columns, ["symbol", "s", "pair"])
        fee_col = self._pick_column(df.columns, ["taker_fee_bps", "fee_bps", "taker_bps", "fee"])
        from_col = self._pick_column(
            df.columns,
            ["valid_from_ts", "from_ts", "start_ts", "start_time", "timestamp", "event_time", "E"],
        )
        to_col = self._pick_column(df.columns, ["valid_to_ts", "to_ts", "end_ts", "end_time"])

        if fee_col is None:
            self.logger.warning(f"No fee column in the fee schedule file: {path}")
            return {}, str(path.resolve()), 0

        fee_vals = pd.to_numeric(df[fee_col], errors="coerce")
        if from_col is not None:
            from_vals = self._coerce_timestamp_ms(df[from_col])
        else:
            from_vals = pd.Series([0] * len(df), index=df.index, dtype="int64")

        if to_col is not None:
            to_vals = self._coerce_timestamp_ms(df[to_col]).fillna(MAX_TS_MS)
        else:
            to_vals = pd.Series([MAX_TS_MS] * len(df), index=df.index, dtype="int64")

        if symbol_col is not None:
            symbols = df[symbol_col].astype(str).str.upper().str.strip().replace({"": "*", "NAN": "*", "NONE": "*"})
        else:
            symbols = pd.Series(["*"] * len(df), index=df.index, dtype=object)

        schedule_df = pd.DataFrame(
            {
                "symbol": symbols,
                "from_ts": pd.to_numeric(from_vals, errors="coerce"),
                "to_ts": pd.to_numeric(to_vals, errors="coerce"),
                "fee_bps": fee_vals,
            }
        )

        schedule_df = schedule_df.replace([np.inf, -np.inf], np.nan)
        schedule_df = schedule_df.dropna(subset=["from_ts", "to_ts", "fee_bps"]).copy()
        schedule_df["from_ts"] = schedule_df["from_ts"].clip(lower=0, upper=MAX_TS_MS).astype("int64")
        schedule_df["to_ts"] = schedule_df["to_ts"].clip(lower=0, upper=MAX_TS_MS).astype("int64")
        schedule_df["fee_bps"] = schedule_df["fee_bps"].astype("float64")

        schedule_df = schedule_df[schedule_df["to_ts"] >= schedule_df["from_ts"]].copy()
        if schedule_df.empty:
            return {}, str(path.resolve()), 0

        fee_schedule_by_symbol: Dict[str, List[Tuple[int, int, float]]] = {}
        for row in schedule_df.itertuples(index=False):
            sym = str(row.symbol).upper().strip() or "*"
            fee_schedule_by_symbol.setdefault(sym, []).append(
                (int(row.from_ts), int(row.to_ts), float(row.fee_bps))
            )

        for sym, entries in fee_schedule_by_symbol.items():
            entries.sort(key=lambda x: (x[0], x[1], x[2]))

        return fee_schedule_by_symbol, str(path.resolve()), int(len(schedule_df))

    def _find_parquet_file(self, name_hints: List[str], required: bool = False) -> Optional[Path]:
        hints = [str(h).lower().strip() for h in name_hints if str(h).strip()]
        candidates: List[Path] = []
        for p in self.replay_data_dir.rglob("*.parquet"):
            if not p.is_file():
                continue
            path_l = str(p).replace("\\", "/").lower()
            if hints and not any(h in path_l for h in hints):
                continue
            candidates.append(p)

        if not candidates:
            if required:
                raise ValueError(
                    f"Replay parquet not found. hints={hints}, root={self.replay_data_dir}"
                )
            return None

        candidates.sort(key=lambda p: (p.stat().st_mtime, str(p)), reverse=True)
        return candidates[0].resolve()

    @staticmethod
    def _pick_column(columns: Any, candidates: List[str]) -> Optional[str]:
        source = list(columns)
        if not source:
            return None

        lower_map = {str(col).lower(): str(col) for col in source}
        for candidate in candidates:
            key = str(candidate).lower()
            if key in lower_map:
                return lower_map[key]

        def _compact(value: str) -> str:
            return "".join(ch for ch in str(value).lower() if ch.isalnum())

        compact_map = {_compact(col): str(col) for col in source}
        for candidate in candidates:
            key = _compact(candidate)
            if key in compact_map:
                return compact_map[key]
        return None

    @staticmethod
    def _coerce_timestamp_ms(values: pd.Series) -> pd.Series:
        numeric = pd.to_numeric(values, errors="coerce")
        result = pd.Series(np.nan, index=values.index, dtype="float64")

        numeric_mask = numeric.notna()
        if numeric_mask.any():
            nums = numeric[numeric_mask].astype("float64")
            abs_nums = nums.abs()
            ms_vals = nums.copy()

            ns_mask = abs_nums >= 1e17
            us_mask = (abs_nums >= 1e14) & (abs_nums < 1e17)
            ms_mask = (abs_nums >= 1e11) & (abs_nums < 1e14)
            sec_mask = abs_nums < 1e11

            ms_vals.loc[ns_mask] = nums.loc[ns_mask] / 1_000_000.0
            ms_vals.loc[us_mask] = nums.loc[us_mask] / 1_000.0
            ms_vals.loc[ms_mask] = nums.loc[ms_mask]
            ms_vals.loc[sec_mask] = nums.loc[sec_mask] * 1_000.0

            result.loc[numeric_mask] = ms_vals

        non_numeric_mask = ~numeric_mask
        if non_numeric_mask.any():
            dt = pd.to_datetime(values[non_numeric_mask], errors="coerce", utc=True)
            dt_ms = pd.Series(np.nan, index=dt.index, dtype="float64")
            valid_dt = dt.notna()
            if valid_dt.any():
                dt_ms.loc[valid_dt] = (dt.loc[valid_dt].astype("int64") // 1_000_000).astype("float64")
            result.loc[non_numeric_mask] = dt_ms

        return result.round()

    def _flush_artifacts(self):
        try:
            self.session_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.logger.warning(f"Could not create the artifact directory: {self.session_dir} ({exc})")
            return

        fills_path = self.session_dir / "fills.parquet"
        trades_path = self.session_dir / "trades_closed.parquet"
        positions_path = self.session_dir / "positions_timeline.parquet"

        self._write_records_parquet(fills_path, self.fills_records)
        self._write_records_parquet(trades_path, self.trades_closed_records)
        self._write_records_parquet(positions_path, self.positions_records)
        self._write_price_series_parquet(self.session_dir / "price_series.parquet")
        wallet_timeline = list(self.wallet.timeline) if self.wallet is not None else []
        self._write_records_parquet(self.session_dir / "wallet_timeline.parquet", wallet_timeline)

    def _write_price_series_parquet(self, path: Path) -> bool:
        # Price source = klines last traded price.
        # There is no order book / depth; best_bid_px == best_ask_px == klines price and
        # the spread is not modeled. So there is no real bid/ask split;
        # we write a single "close" column (the observed trade price).
        try:
            index = self.quote_index_by_symbol.get(self.default_symbol)
            if index is None and len(self.quote_index_by_symbol) == 1:
                index = next(iter(self.quote_index_by_symbol.values()))
            if index is None or index.timestamps.size == 0:
                df = pd.DataFrame(columns=["timestamp", "close"])
            else:
                df = pd.DataFrame(
                    {
                        "timestamp": index.timestamps,
                        "close": index.best_bid_px,
                    }
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(path, index=False)
            return True
        except Exception as exc:
            self.logger.warning(f"Writing the price series parquet failed: {path} ({exc})")
            return False

    def _write_records_parquet(self, path: Path, records: List[Dict[str, Any]]) -> bool:
        try:
            df = pd.DataFrame(records if records else [])
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(path, index=False)
            return True
        except Exception as exc:
            self.logger.warning(f"Writing the parquet failed: {path} ({exc})")
            return False

    def _next_trade_id(self, symbol: str, ts_ms: int) -> str:
        self._trade_seq += 1
        sym = str(symbol).upper().strip() or "UNKNOWN"
        return f"{sym}_{int(ts_ms)}_{self._trade_seq:06d}"

    def _next_fill_id(self) -> str:
        self._fill_seq += 1
        return f"{self.session_id}_fill_{self._fill_seq:08d}"

    def _reset_runtime_state(self):
        self.processed_count = 0
        self.dropped_count = 0
        self.published_count = 0
        self.guarded_count = 0
        self.stale_guard_count = 0
        self.missing_quote_count = 0
        self.insufficient_quote_count = 0
        self.invalid_fill_guard_count = 0
        self.ruin_guard_count = 0
        self.insufficient_balance_guard_count = 0

        # Fresh wallet: balance/equity start from scratch on every configure.
        self.wallet = Wallet(
            initial_balance=self.initial_balance,
            equity_fraction=self.equity_fraction,
            leverage=self.leverage,
        )

        self.quote_index_by_symbol = {}
        self.fee_schedule_by_symbol = {}
        self.replay_dataset_paths = {
            "klines": None,
            "fee_schedule": None,
            "trade": None,
            "markprice": None,
            "funding": None,
        }
        self.replay_dataset_rows = {
            "klines": 0,
            "fee_schedule": 0,
            "trade": 0,
            "markprice": 0,
            "funding": 0,
        }

        self.positions = {}
        self.fills_records = []
        self.trades_closed_records = []
        self.positions_records = []
        self._trade_seq = 0
        self._fill_seq = 0

        self.total_trades = 0
        self.win_trades = 0
        self.loss_trades = 0
        self.flat_trades = 0
        self.long_trades = 0
        self.short_trades = 0
        self.flip_count = 0

        self.gross_bps_sum = 0.0
        self.net_bps_sum = 0.0
        self.cumulative_net_bps = 0.0
        self.peak_cumulative_net_bps = 0.0
        self.max_drawdown_bps = 0.0

        self.gross_pnl_quote_sum = 0.0
        self.net_pnl_quote_sum = 0.0
        self.cumulative_net_pnl_quote = 0.0
        self.peak_cumulative_net_pnl_quote = 0.0
        self.max_drawdown_quote = 0.0
        self.hold_minutes_sum = 0.0
        self.hold_minutes_count = 0

        self.net_return_count = 0
        self.net_return_mean = 0.0
        self.net_return_m2 = 0.0
        self.downside_sq_sum = 0.0

        self.win_bps_sum = 0.0
        self.loss_bps_sum = 0.0
        self.best_trade_bps: Optional[float] = None
        self.worst_trade_bps: Optional[float] = None
        self.current_win_streak = 0
        self.max_win_streak = 0
        self.current_loss_streak = 0
        self.max_loss_streak = 0
        self.holding_ms_sum = 0.0
        self.first_entry_ts_ms: Optional[float] = None
        self.last_exit_ts_ms: Optional[float] = None

    @staticmethod
    def _as_float(value: Any, default: float = 0.0) -> float:
        if value is None or value == "":
            return float(default)
        try:
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                return float(default)
            return float(f)
        except Exception:
            return float(default)

    @staticmethod
    def _as_optional_str(value: Any) -> Optional[str]:
        if value is None:
            return None
        s = str(value).strip()
        if s.lower() in {"none", "null"}:
            return None
        return s if s else None

    @staticmethod
    def _as_optional_int(value: Any, field_name: str = "value") -> Optional[int]:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except Exception as exc:
            raise ValueError(f"{field_name} must be an integer") from exc

    @staticmethod
    def _as_optional_float(value: Any, field_name: str = "value") -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                raise ValueError(f"{field_name} must be a finite number")
            return float(f)
        except Exception as exc:
            raise ValueError(f"{field_name} must be a decimal number") from exc

    @staticmethod
    def _as_optional_bool(value: Any) -> Optional[bool]:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return bool(value)
        if isinstance(value, (int, float)):
            return bool(int(value))
        s = str(value).strip().lower()
        if s in {"1", "true", "t", "yes", "y", "on"}:
            return True
        if s in {"0", "false", "f", "no", "n", "off"}:
            return False
        raise ValueError(f"Expected a boolean value: {value}")

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return int(default)

    @staticmethod
    def _parse_tp_sl_config(raw: Any) -> Optional[Dict[str, Any]]:
        """Validates the TP/SL config coming from label_spec. None/missing means the
        barrier mode is off (old behavior)."""
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("tp_sl config must be a dict")

        def _pos_float(value: Any, name: str) -> float:
            try:
                f = float(value)
            except Exception as exc:
                raise ValueError(f"tp_sl.{name} must be a number") from exc
            if not math.isfinite(f) or f <= 0.0:
                raise ValueError(f"tp_sl.{name} must be positive and finite")
            return f

        tp_value = _pos_float(raw.get("tp_value"), "tp_value")
        sl_value = _pos_float(raw.get("sl_value"), "sl_value")
        tie_break_policy = str(raw.get("tie_break_policy") or "conservative_sl_wins").strip().lower()
        valid_tie = {"conservative_sl_wins", "optimistic_tp_wins", "drop_ambiguous", "keep_ambiguous"}
        if tie_break_policy not in valid_tie:
            raise ValueError(f"Invalid tp_sl.tie_break_policy: {tie_break_policy}")
        return {
            "tp_value": tp_value,
            "sl_value": sl_value,
            "tie_break_policy": tie_break_policy,
        }

    def _execution_ts_from_decision_ts(self, decision_ts: int) -> int:
        # Remove look-ahead: the information of signal bar T is only complete at its close
        # (T+bar_ms); the earliest honest entry/application is the next bar. The entry fill also
        # happens at that bar's open (parity with label entry offset_bars=1 + open).
        return int(decision_ts) + int(self.bar_interval_ms)

    def _resolve_exit_intent(self, payload: Dict[str, Any]) -> bool:
        """Intent to close the open position. The rule-based strategy sends `signal="EXIT"` (it
        arrives with action=0) or an explicit `exit=True` flag. Model-based decisions do not carry
        a `signal` field; their exits are managed by the barrier/horizon -> returns False here."""
        if not isinstance(payload, dict):
            return False
        exit_flag = payload.get("exit")
        if isinstance(exit_flag, bool) and exit_flag:
            return True
        signal = str(payload.get("signal") or "").strip().upper()
        return signal == "EXIT"

    def _resolve_action(self, payload: Dict[str, Any]) -> int:
        if not isinstance(payload, dict):
            return 0

        raw = payload.get("action")
        if raw is not None and raw != "":
            try:
                numeric = int(float(raw))
                if numeric > 0:
                    return 1
                if numeric < 0:
                    return -1
                return 0
            except Exception:
                pass

            s = str(raw).strip().lower()
            if s in {"long", "buy", "bull", "up"}:
                return 1
            if s in {"short", "sell", "bear", "down"}:
                return -1
            if s in {"flat", "hold", "none", "neutral"}:
                return 0

        side = str(payload.get("side", "")).strip().lower()
        if side in {"long", "buy"}:
            return 1
        if side in {"short", "sell"}:
            return -1
        return 0

    @staticmethod
    def _generate_session_id() -> str:
        return datetime.now(timezone.utc).strftime("paperbroker_%Y%m%dT%H%M%SZ")

    @staticmethod
    def _parquet_row_count(path: Path) -> int:
        try:
            import pyarrow.parquet as pq

            return int(pq.ParquetFile(path).metadata.num_rows)
        except Exception:
            try:
                return int(len(pd.read_parquet(path)))
            except Exception:
                return 0

    def get_stats(self) -> Dict[str, Any]:
        return {
            "started": bool(self.started),
            "session_id": self.session_id,
            "input_topic": self.input_topic,
            "fills_topic": self.fills_topic,
            "trades_closed_topic": self.trades_closed_topic,
            "positions_topic": self.positions_topic,
            "processed_count": int(self.processed_count),
            "published_count": int(self.published_count),
            "dropped_count": int(self.dropped_count),
            "guarded_count": int(self.guarded_count),
            "stale_guard_count": int(self.stale_guard_count),
            "missing_quote_count": int(self.missing_quote_count),
            "insufficient_quote_count": int(self.insufficient_quote_count),
            "invalid_fill_guard_count": int(self.invalid_fill_guard_count),
            "ruin_guard_count": int(self.ruin_guard_count),
            "insufficient_balance_guard_count": int(self.insufficient_balance_guard_count),
            "open_positions": int(len(self.positions)),
            "performance_metrics": self._compute_performance_metrics(),
            "wallet_summary": self.wallet.summary() if self.wallet is not None else {},
            "quote_symbols": sorted(list(self.quote_index_by_symbol.keys())),
            "klines_symbols": sorted(list(self.quote_index_by_symbol.keys())),
            "dataset_paths": dict(self.replay_dataset_paths),
            "dataset_rows": dict(self.replay_dataset_rows),
            "session_dir": str(self.session_dir),
            "start_ts": self.start_ts,
            "end_ts": self.end_ts,
        }
