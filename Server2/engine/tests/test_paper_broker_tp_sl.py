import asyncio
import math
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from paper_broker_runner import OpenPosition, PaperBrokerRunner, SymbolQuoteIndex  # noqa: E402

BAR_MS = 60_000
BASE_MS = 1_700_000_000_000


def _index_from_bars(bars, symbol="BTCUSDT"):
    """bars: list of (ts, high, low, close). Builds a SymbolQuoteIndex."""
    rows = []
    for ts, high, low, close in bars:
        rows.append(
            {
                "symbol": symbol,
                "timestamp": int(ts),
                "best_bid_px": float(close),
                "best_ask_px": float(close),
                "best_bid_qty": 1.0,
                "best_ask_qty": 1.0,
                "spread_bps": 0.0,
                "high_px": float(high),
                "low_px": float(low),
            }
        )
    return SymbolQuoteIndex(pd.DataFrame(rows))


def _position(*, side, entry_price=100.0, entry_ts=BASE_MS, holding_bars=5, symbol="BTCUSDT"):
    return OpenPosition(
        trade_id="t1",
        symbol=symbol,
        side=int(side),
        qty=1.0,
        entry_ts=int(entry_ts),
        entry_price=float(entry_price),
        entry_bid_px=float(entry_price),
        entry_ask_px=float(entry_price),
        entry_notional=float(entry_price),
        leverage=1.0,
        planned_exit_ts=int(entry_ts + holding_bars * BAR_MS),
        holding_bars=int(holding_bars),
        est_cost_bps_at_entry=0.0,
        decision_fee_bps_at_entry=0.0,
        decision_spread_bps_at_entry=0.0,
        decision_slippage_bps_at_entry=0.0,
        decision_timestamp=int(entry_ts),
        model_id=None,
        source_mode=None,
        source_topic=None,
        entry_reason_code="trade_signal_open",
    )


def _runner_with_index(index, tp_sl):
    runner = PaperBrokerRunner()
    runner.quote_index_by_symbol = {index.symbol: index}
    runner.tp_sl = tp_sl
    return runner


class ResolveBarrierExitTests(unittest.TestCase):
    TP_SL = {"tp_value": 0.01, "sl_value": 0.01, "tie_break_policy": "conservative_sl_wins"}

    def test_long_tp_hit(self):
        # entry=100, tp=101, sl=99. high 101.5 at bar3 -> tp_first @ bar3.
        bars = [
            (BASE_MS + 1 * BAR_MS, 100.5, 99.8, 100.2),
            (BASE_MS + 2 * BAR_MS, 100.8, 99.9, 100.5),
            (BASE_MS + 3 * BAR_MS, 101.5, 100.4, 101.2),
            (BASE_MS + 4 * BAR_MS, 102.0, 101.0, 101.8),
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        self.assertIsNotNone(result)
        hit_type, hit_ts, price = result
        self.assertEqual(hit_type, "tp_first")
        self.assertEqual(hit_ts, BASE_MS + 3 * BAR_MS)
        self.assertAlmostEqual(price, 101.0, places=6)

    def test_long_sl_hit(self):
        bars = [
            (BASE_MS + 1 * BAR_MS, 100.3, 99.7, 100.0),
            (BASE_MS + 2 * BAR_MS, 100.1, 98.5, 98.8),  # low 98.5 <= 99 -> sl
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        hit_type, hit_ts, price = result
        self.assertEqual(hit_type, "sl_first")
        self.assertEqual(hit_ts, BASE_MS + 2 * BAR_MS)
        self.assertAlmostEqual(price, 99.0, places=6)

    def test_short_tp_hit(self):
        # short: tp=99 (low<=99), sl=101 (high>=101)
        bars = [
            (BASE_MS + 1 * BAR_MS, 100.2, 99.5, 99.8),
            (BASE_MS + 2 * BAR_MS, 100.0, 98.5, 99.0),  # low 98.5 <= 99 -> tp
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=-1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        hit_type, hit_ts, price = result
        self.assertEqual(hit_type, "tp_first")
        self.assertAlmostEqual(price, 99.0, places=6)

    def test_short_sl_hit(self):
        bars = [
            (BASE_MS + 1 * BAR_MS, 101.5, 100.2, 101.0),  # high 101.5 >= 101 -> sl
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=-1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        hit_type, _hit_ts, price = result
        self.assertEqual(hit_type, "sl_first")
        self.assertAlmostEqual(price, 101.0, places=6)

    def test_same_bar_tie_break_conservative_sl(self):
        # Both tp and sl in the same bar: conservative -> sl.
        bars = [(BASE_MS + 1 * BAR_MS, 101.5, 98.5, 100.0)]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        self.assertEqual(result[0], "sl_first")

    def test_same_bar_tie_break_optimistic_tp(self):
        tp_sl = {"tp_value": 0.01, "sl_value": 0.01, "tie_break_policy": "optimistic_tp_wins"}
        bars = [(BASE_MS + 1 * BAR_MS, 101.5, 98.5, 100.0)]
        runner = _runner_with_index(_index_from_bars(bars), tp_sl)
        pos = _position(side=1)
        result = runner._resolve_barrier_exit(pos, pos.planned_exit_ts)
        self.assertEqual(result[0], "tp_first")

    def test_no_touch_returns_none(self):
        bars = [
            (BASE_MS + 1 * BAR_MS, 100.4, 99.7, 100.1),
            (BASE_MS + 2 * BAR_MS, 100.5, 99.6, 100.0),
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=1)
        self.assertIsNone(runner._resolve_barrier_exit(pos, pos.planned_exit_ts))

    def test_barrier_disabled_returns_none(self):
        bars = [(BASE_MS + 1 * BAR_MS, 101.5, 98.5, 100.0)]
        runner = _runner_with_index(_index_from_bars(bars), None)
        pos = _position(side=1)
        self.assertIsNone(runner._resolve_barrier_exit(pos, pos.planned_exit_ts))

    def test_window_bounded_by_upto_ts(self):
        # Window [entry, exit): tp at bar4 (planned_exit=bar5 excluded). With upto=bar2
        # the window is [entry, bar2) -> tp is not seen yet.
        bars = [
            (BASE_MS + 1 * BAR_MS, 100.4, 99.7, 100.1),
            (BASE_MS + 2 * BAR_MS, 100.5, 99.6, 100.2),
            (BASE_MS + 4 * BAR_MS, 101.6, 100.0, 101.3),
        ]
        runner = _runner_with_index(_index_from_bars(bars), self.TP_SL)
        pos = _position(side=1)
        self.assertIsNone(runner._resolve_barrier_exit(pos, BASE_MS + 2 * BAR_MS))
        # Looking at the whole window, tp is seen.
        self.assertIsNotNone(runner._resolve_barrier_exit(pos, pos.planned_exit_ts))


class ParseTpSlConfigTests(unittest.TestCase):
    def test_none_passthrough(self):
        self.assertIsNone(PaperBrokerRunner._parse_tp_sl_config(None))

    def test_valid(self):
        cfg = PaperBrokerRunner._parse_tp_sl_config(
            {"tp_value": 0.003, "sl_value": 0.002, "tie_break_policy": "conservative_sl_wins", "side": "long"}
        )
        self.assertAlmostEqual(cfg["tp_value"], 0.003)
        self.assertEqual(cfg["tie_break_policy"], "conservative_sl_wins")

    def test_invalid_value_raises(self):
        with self.assertRaises(ValueError):
            PaperBrokerRunner._parse_tp_sl_config({"tp_value": 0.0, "sl_value": 0.002})

    def test_invalid_tie_break_raises(self):
        with self.assertRaises(ValueError):
            PaperBrokerRunner._parse_tp_sl_config({"tp_value": 0.003, "sl_value": 0.002, "tie_break_policy": "bogus"})


class EndToEndBarrierExitTests(unittest.TestCase):
    def _write_klines_1m(self, data_dir: Path):
        rows = []
        # Starts at 100. timeframe=5m -> bar_interval=5*BAR_MS; if the decision is at BASE_MS,
        # the entry (execution) is at i=5 (the next 5m bar, no look-ahead). The tp spike is at i=6
        # (after the entry) with high 101.5 (tp @ 1%). Real 1m OHLCV schema.
        highs = {6: 101.5}
        # Entry bar (i=5) open != close: locks in that the open-fill PnL uses open instead of close.
        opens = {5: 100.0}
        closes = {5: 100.4}
        for i in range(0, 12):
            ts = BASE_MS + i * BAR_MS
            close = closes.get(i, 100.0)
            open_ = opens.get(i, close)
            high = highs.get(i, max(open_, close) + 0.3)
            low = min(open_, close) - 0.3
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "BTCUSDT",
                    "price_open": open_,
                    "price_high": high,
                    "price_low": low,
                    "price_close": close,
                    "price_volume": 10.0,
                }
            )
        df = pd.DataFrame(rows)
        # the file name must contain a date for date-based file selection.
        day = "2023-11-14"
        df.to_parquet(data_dir / f"BTCUSDT-klines-1m-{day}.parquet", index=False)

    def test_long_tp_barrier_close(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp) / "data"
                data_dir.mkdir()
                artifact_dir = Path(tmp) / "artifacts"
                self._write_klines_1m(data_dir)

                runner = PaperBrokerRunner()
                await runner.configure(
                    {
                        "symbol": "BTCUSDT",
                        "timeframe": "5m",
                        "data_dir": str(data_dir),
                        "artifact_root": str(artifact_dir),
                        "session_id": "test_session",
                        "order_qty": 1.0,
                        "start_ts": BASE_MS,
                        "end_ts": BASE_MS + 12 * BAR_MS,
                        "tp_sl": {
                            "tp_value": 0.01,
                            "sl_value": 0.01,
                            "tie_break_policy": "conservative_sl_wins",
                            "side": "long",
                        },
                    }
                )
                await runner.start()
                await runner.process_decision_payload(
                    {
                        "symbol": "BTCUSDT",
                        "timestamp": BASE_MS,
                        "action": 1,
                        "holding_bars": 5,
                        "fee_bps": 5.0,
                        "spread_bps": 2.0,
                        "slippage_bps": 0.0,
                        "est_cost_bps": 7.0,
                    }
                )
                await runner.stop()
                return list(runner.trades_closed_records)

        trades = asyncio.run(_run())
        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade["close_reason_code"], "tp_barrier_exit")
        # Entry at i=5 (BASE_MS+5*BAR_MS, no look-ahead), tp barrier at i=6.
        self.assertEqual(trade["entry_ts"], BASE_MS + 5 * BAR_MS)
        self.assertAlmostEqual(trade["entry_fill_price"], 100.0, places=6)
        self.assertEqual(trade["exit_ts"], BASE_MS + 6 * BAR_MS)
        self.assertAlmostEqual(trade["exit_fill_price"], 101.0, places=6)
        # Cost model: realized_cost = fee + spread + slippage.
        self.assertAlmostEqual(trade["realized_cost_bps"], 7.0, places=6)
        expected_gross = math.log(101.0 / 100.0) * 10_000.0
        self.assertAlmostEqual(trade["gross_return_bps"], expected_gross, places=3)
        self.assertAlmostEqual(
            trade["realized_net_bps"], expected_gross - 7.0, places=3
        )

    def test_exit_signal_closes_position_no_action_holds(self):
        # The EXIT signal closes the open position; NO_ACTION (action=0, no signal) keeps it.
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp) / "data"
                data_dir.mkdir()
                self._write_klines_1m(data_dir)
                runner = PaperBrokerRunner()
                await runner.configure(
                    {
                        "symbol": "BTCUSDT",
                        "timeframe": "5m",
                        "data_dir": str(data_dir),
                        "artifact_root": str(Path(tmp) / "artifacts"),
                        "session_id": "exit_session",
                        "order_qty": 1.0,
                        "start_ts": BASE_MS,
                        "end_ts": BASE_MS + 12 * BAR_MS,
                    }
                )
                await runner.start()
                # Open a position (wide holding -> planned_exit is far ahead).
                await runner.process_decision_payload(
                    {"symbol": "BTCUSDT", "timestamp": BASE_MS, "action": 1, "holding_bars": 20}
                )
                opened = runner.positions.get("BTCUSDT") is not None
                # NO_ACTION: must not touch the position.
                await runner.process_decision_payload(
                    {"symbol": "BTCUSDT", "timestamp": BASE_MS + BAR_MS, "action": 0}
                )
                still_open = runner.positions.get("BTCUSDT") is not None
                trades_before_exit = len(runner.trades_closed_records)
                # EXIT: must close the position.
                await runner.process_decision_payload(
                    {"symbol": "BTCUSDT", "timestamp": BASE_MS + 2 * BAR_MS, "action": 0, "signal": "EXIT"}
                )
                closed_after_exit = runner.positions.get("BTCUSDT") is None
                await runner.stop()
                return opened, still_open, trades_before_exit, closed_after_exit, list(runner.trades_closed_records)

        opened, still_open, trades_before_exit, closed_after_exit, trades = asyncio.run(_run())
        self.assertTrue(opened)
        self.assertTrue(still_open)  # NO_ACTION keeps the position
        self.assertEqual(trades_before_exit, 0)
        self.assertTrue(closed_after_exit)  # EXIT closes the position
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["close_reason_code"], "signal_exit")
        self.assertEqual(trades[0]["exit_ts"], BASE_MS + 7 * BAR_MS)

    def test_wrong_symbol_raises(self):
        # Clean cutover: an ETHUSDT run while the directory only has BTCUSDT -> a clear
        # error instead of a silent BTCUSDT replay.
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = Path(tmp) / "data"
                data_dir.mkdir()
                self._write_klines_1m(data_dir)  # writes BTCUSDT only
                runner = PaperBrokerRunner()
                await runner.configure(
                    {
                        "symbol": "ETHUSDT",
                        "timeframe": "5m",
                        "data_dir": str(data_dir),
                        "artifact_root": str(Path(tmp) / "artifacts"),
                        "session_id": "test_session",
                        "order_qty": 1.0,
                        "start_ts": BASE_MS,
                        "end_ts": BASE_MS + 8 * BAR_MS,
                    }
                )

        with self.assertRaises(ValueError):
            asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
