"""Live aggregator <-> precompute bit-parity test (Phase 1 verification).

Principle: the SAME raw trade data goes through two paths and the result must be bit-identical:
  (A) precompute path : raw aggTrade CSV -> _prepare_aggtrade_work ->
                        _aggregate_prepared_aggtrade (bulk, day grid)
  (B) live path       : the same events as dicts -> build_aggtrade_bar (single bar)

This proves that the live single-bar bridge is identical to the bulk path that produces the
normalized parquet read by replay (model inputs are not corrupted).

NO data file is REQUIRED: trades are generated deterministically inside the test.
"""

import csv
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from live.live_aggregator import build_aggtrade_bar, build_klines_1m_bar  # noqa: E402
from tools.source_precompute.build_source_buckets import (  # noqa: E402
    _aggregate_prepared_aggtrade,
    _prepare_aggtrade_work,
)
from tools.source_precompute.build_klines_dataset import _normalize_kline_frame  # noqa: E402


SYMBOL = "BTCUSDT"
DATE_TOKEN = "2025-01-06"
DAY_START_MS = int(
    datetime.strptime(DATE_TOKEN, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000
)
TF_5M = 5 * 60 * 1000
TF_1H = 60 * 60 * 1000


def _gen_trades_for_bar(*, bar_open_ms: int, timeframe_ms: int, n: int, seed: int, first_agg_id: int):
    """Generates n deterministic aggTrades for a bar window (list of dicts)."""
    rng = np.random.default_rng(seed)
    # Spread the event times over the bar window (-1 ms so none lands exactly on the close).
    offsets = np.sort(rng.integers(0, timeframe_ms - 1, size=n))
    trades = []
    agg_id = first_agg_id
    trade_id = first_agg_id * 10
    for k in range(n):
        ts = int(bar_open_ms + int(offsets[k]))
        price = round(float(50000.0 + rng.normal(0.0, 25.0)), 2)
        qty = round(float(abs(rng.normal(0.5, 0.3)) + 1e-3), 4)
        maker = bool(rng.integers(0, 2))
        count = int(rng.integers(1, 5))  # how many trades this aggregate covers
        first_tid = trade_id
        last_tid = trade_id + count - 1
        trades.append(
            {
                "a": agg_id,
                "p": price,
                "q": qty,
                "f": first_tid,
                "l": last_tid,
                "T": ts,
                "m": maker,
            }
        )
        agg_id += 1
        trade_id = last_tid + 1
    return trades


def _write_aggtrade_csv(path: Path, all_trades):
    """Writes in the Binance daily aggTrade CSV format (header + rows)."""
    rows = [
        {
            "agg_trade_id": t["a"],
            "price": repr(t["p"]),       # shortest round-trippable repr
            "quantity": repr(t["q"]),
            "first_trade_id": t["f"],
            "last_trade_id": t["l"],
            "transact_time": t["T"],
            "is_buyer_maker": "true" if t["m"] else "false",
        }
        for t in all_trades
    ]
    fieldnames = [
        "agg_trade_id",
        "price",
        "quantity",
        "first_trade_id",
        "last_trade_id",
        "transact_time",
        "is_buyer_maker",
    ]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


class AggtradeBarParityTests(unittest.TestCase):
    def _reference_day(self, csv_path: Path, timeframe_ms: int) -> pd.DataFrame:
        work, _rows_in, _sym, day_start_ms = _prepare_aggtrade_work(input_path=csv_path)
        self.assertEqual(day_start_ms, DAY_START_MS)
        return _aggregate_prepared_aggtrade(
            work=work,
            symbol=SYMBOL,
            day_start_ms=day_start_ms,
            timeframe_ms=timeframe_ms,
        )

    def _run_parity(self, *, timeframe_ms: int, bar_indices, seed_base: int):
        # Generate trades for each bar; write them all to one CSV (precompute processes the whole day).
        bars = {}
        all_trades = []
        agg_cursor = 1
        for j, bar_idx in enumerate(bar_indices):
            bar_open = DAY_START_MS + bar_idx * timeframe_ms
            n = 150 + 17 * j
            trades = _gen_trades_for_bar(
                bar_open_ms=bar_open,
                timeframe_ms=timeframe_ms,
                n=n,
                seed=seed_base + j,
                first_agg_id=agg_cursor,
            )
            agg_cursor += n + 5
            bars[bar_open] = trades
            all_trades.extend(trades)

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / f"{SYMBOL}-aggTrades-{DATE_TOKEN}.csv"
            _write_aggtrade_csv(csv_path, all_trades)
            ref_day = self._reference_day(csv_path, timeframe_ms)

        for bar_open, trades in bars.items():
            ref_row = ref_day.loc[ref_day["timestamp"] == bar_open].reset_index(drop=True)
            self.assertEqual(len(ref_row), 1, f"reference bar missing: {bar_open}")
            live_row = build_aggtrade_bar(
                events=trades,
                symbol=SYMBOL,
                bar_open_ms=bar_open,
                timeframe_ms=timeframe_ms,
            )
            pd.testing.assert_frame_equal(
                live_row,
                ref_row,
                check_dtype=True,
                check_exact=True,
            )

        # Empty bar (no trades in the CSV): live([]) must be identical to the reference empty bar.
        empty_bar = DAY_START_MS + (max(bar_indices) + 3) * timeframe_ms
        ref_empty = ref_day.loc[ref_day["timestamp"] == empty_bar].reset_index(drop=True)
        self.assertEqual(len(ref_empty), 1)
        live_empty = build_aggtrade_bar(
            events=[],
            symbol=SYMBOL,
            bar_open_ms=empty_bar,
            timeframe_ms=timeframe_ms,
        )
        pd.testing.assert_frame_equal(live_empty, ref_empty, check_dtype=True, check_exact=True)

    def test_parity_5m(self):
        self._run_parity(timeframe_ms=TF_5M, bar_indices=[36, 100, 201], seed_base=1000)

    def test_parity_1h(self):
        self._run_parity(timeframe_ms=TF_1H, bar_indices=[3, 9, 17], seed_base=2000)

    def test_rejects_unaligned_bar(self):
        with self.assertRaises(Exception):
            build_aggtrade_bar(
                events=[],
                symbol=SYMBOL,
                bar_open_ms=DAY_START_MS + 123,  # not aligned to 5m
                timeframe_ms=TF_5M,
            )


class Klines1mParityTests(unittest.TestCase):
    def test_klines_1m_matches_normalize(self):
        open_ms = DAY_START_MS + 42 * 60 * 1000
        k = {
            "t": open_ms,
            "o": "50010.5",
            "h": "50080.0",
            "l": "49990.25",
            "c": "50060.75",
            "v": "123.456",
            "x": True,
        }
        live = build_klines_1m_bar(kline=k, symbol=SYMBOL)

        raw = pd.DataFrame(
            {
                "open_time": [k["t"]],
                "open": [k["o"]],
                "high": [k["h"]],
                "low": [k["l"]],
                "close": [k["c"]],
                "volume": [k["v"]],
            }
        )
        ref = _normalize_kline_frame(raw, symbol=SYMBOL).reset_index(drop=True)
        pd.testing.assert_frame_equal(live, ref, check_dtype=True, check_exact=True)


if __name__ == "__main__":
    unittest.main()
