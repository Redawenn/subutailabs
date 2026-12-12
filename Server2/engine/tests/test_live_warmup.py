"""live_warmup tests.

- warmup_bar_ring: seeds the ring from normalized parquet; the base_frame built from the ring
  must be bit-identical to the one built from disk (_load_base_range) (warmup ≡ backtest lookback).
- rest_klines_to_quote_frame: converts REST kline arrays into a 1m OHLCV frame.
"""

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

from live.live_aggregator import build_aggtrade_bar  # noqa: E402
from live.live_ring_buffer import LiveBarRing, LiveQuoteRing  # noqa: E402
import asyncio  # noqa: E402

from live.live_ring_buffer import LiveBarRing as _LiveBarRing  # noqa: E402
from live.live_warmup import (  # noqa: E402
    is_price_only_warmable,
    rest_klines_to_quote_frame,
    warmup_bar_ring,
    warmup_bar_ring_from_rest_klines,
    warmup_quote_ring_from_frame,
)
from market_data_paths import normalized_parquet_filename  # noqa: E402
from training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner  # noqa: E402

SYMBOL = "BTCUSDT"
DATE_TOKEN = "2025-01-06"
DAY_START_MS = int(
    datetime.strptime(DATE_TOKEN, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000
)
TF_5M = 5 * 60 * 1000


def _gen_bar_events(*, bar_open_ms, n, seed, first_agg_id):
    rng = np.random.default_rng(seed)
    offsets = np.sort(rng.integers(0, TF_5M - 1, size=n))
    events = []
    agg_id = first_agg_id
    tid = first_agg_id * 10
    for k in range(n):
        events.append({
            "a": agg_id, "p": round(float(50000.0 + rng.normal(0, 20)), 2),
            "q": round(float(abs(rng.normal(0.5, 0.2)) + 1e-3), 4),
            "f": tid, "l": tid, "T": int(bar_open_ms + int(offsets[k])),
            "m": bool(rng.integers(0, 2)),
        })
        agg_id += 1
        tid += 1
    return events


class WarmupBarRingParityTests(unittest.TestCase):
    def test_warmup_seed_equals_disk_base_range(self):
        n_bars = 8
        requested_fields = ["price_close", "price_volume", "vwap"]
        bars = []
        agg_cursor = 1
        for i in range(n_bars):
            bar_open = DAY_START_MS + (10 + i) * TF_5M
            ev = _gen_bar_events(bar_open_ms=bar_open, n=100 + i, seed=900 + i, first_agg_id=agg_cursor)
            agg_cursor += 200
            bars.append(build_aggtrade_bar(events=ev, symbol=SYMBOL, bar_open_ms=bar_open, timeframe_ms=TF_5M))

        start = DAY_START_MS + 10 * TF_5M
        end = DAY_START_MS + (10 + n_bars) * TF_5M

        with tempfile.TemporaryDirectory() as tmp:
            agg_dir = Path(tmp) / "aggtrade"
            agg_dir.mkdir(parents=True, exist_ok=True)
            fname = normalized_parquet_filename(symbol=SYMBOL, source="aggtrade", timeframe="5m", date_token=DATE_TOKEN)
            pd.concat(bars, axis=0, ignore_index=True).to_parquet(agg_dir / fname, index=False, engine="pyarrow")

            runner = FeaturePlanPipelineRunner()
            runner._timeframe = "5m"
            runner._bar_ms = TF_5M
            runner._aggtrade_dir = agg_dir

            disk_base = runner._load_base_range(
                symbol=SYMBOL, start_time_ms=start, end_time_ms=end,
                requested_source_fields=requested_fields, include_builtin_price=False,
            )

            # seed the ring with warmup (max_lookback=n_bars, buffer=0 -> start exactly at bar_open_0)
            ring = LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=128)
            appended = warmup_bar_ring(
                runner=runner, ring=ring, symbol=SYMBOL, timeframe_ms=TF_5M,
                end_ms=end, max_lookback=n_bars, required_groups={"aggtrade"}, buffer_bars=0,
            )
            self.assertEqual(appended, n_bars)
            self.assertEqual(len(ring), n_bars)

            required_fields, required_groups = runner._resolve_required_source_groups(
                requested_source_fields=requested_fields, include_builtin_price=False
            )
            time_grid = runner._build_time_grid_frame(symbol=SYMBOL, start_time_ms=start, end_time_ms=end)
            ring_base = runner._assemble_base_frame(
                time_grid=time_grid, sub_frames=ring.subframes(required_groups),
                required_fields=required_fields, required_groups=required_groups,
            )

        pd.testing.assert_frame_equal(ring_base, disk_base, check_dtype=True, check_exact=True)


class RestKlineConverterTests(unittest.TestCase):
    def test_rest_klines_to_quote_frame(self):
        # Binance /fapi/v1/klines array format: [open_time, o, h, l, c, v, close_time, ...]
        klines = [
            [DAY_START_MS, "50000.0", "50050.0", "49990.0", "50010.0", "12.3", DAY_START_MS + 59_999],
            [DAY_START_MS + 60_000, "50010.0", "50080.0", "50000.0", "50070.0", "8.9", DAY_START_MS + 119_999],
        ]
        frame = rest_klines_to_quote_frame(klines, symbol=SYMBOL)
        self.assertEqual(len(frame), 2)
        self.assertListEqual(
            list(frame.columns),
            ["timestamp", "symbol", "price_open", "price_high", "price_low", "price_close", "price_volume"],
        )
        self.assertEqual(int(frame["timestamp"].iloc[0]), DAY_START_MS)
        self.assertAlmostEqual(float(frame["price_close"].iloc[1]), 50070.0)

        q = LiveQuoteRing(symbol=SYMBOL, maxlen=10)
        loaded = warmup_quote_ring_from_frame(quote_ring=q, quote_frame=frame)
        self.assertEqual(loaded, 2)
        self.assertEqual(len(q), 2)


class PriceOnlyGateTests(unittest.TestCase):
    def test_price_only_true(self):
        self.assertTrue(is_price_only_warmable({"aggtrade"}, {"price_close"}))
        self.assertTrue(is_price_only_warmable({"aggtrade"}, {"price_close", "price_high", "price_low"}))

    def test_rich_models_false(self):
        # rich aggtrade field
        self.assertFalse(is_price_only_warmable({"aggtrade"}, {"vwap"}))
        self.assertFalse(is_price_only_warmable({"aggtrade"}, {"taker_imbalance", "price_close"}))
        # if metrics/markprice are needed
        self.assertFalse(is_price_only_warmable({"aggtrade", "metrics"}, {"price_close"}))
        self.assertFalse(is_price_only_warmable({"markprice"}, {"mark_price"}))
        # empty field
        self.assertFalse(is_price_only_warmable({"aggtrade"}, set()))


class _FakeFeed:
    def __init__(self, klines):
        self._klines = klines

    async def fetch_klines(self, *, symbol, interval, limit, end_time_ms=None):
        return self._klines


class RestKlinesBarWarmupTests(unittest.TestCase):
    def test_rest_klines_fills_bar_ring_excluding_forming(self):
        n_closed = 16
        base = DAY_START_MS + 50 * TF_5M
        klines = []
        for i in range(n_closed + 1):  # the last bar is still forming (not closed) -> must be excluded
            ot = base + i * TF_5M
            close = 50000.0 + i
            klines.append([ot, str(close - 1), str(close + 5), str(close - 5), str(close), "10.0", ot + TF_5M - 1])
        end_ms = base + n_closed * TF_5M  # current tf bar open = open of the forming bar

        ring = _LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=128)
        appended = asyncio.run(
            warmup_bar_ring_from_rest_klines(
                feed=_FakeFeed(klines), ring=ring, symbol=SYMBOL, timeframe="5m",
                timeframe_ms=TF_5M, end_ms=end_ms, max_lookback=14,
            )
        )
        self.assertEqual(appended, n_closed)  # the forming bar is excluded
        self.assertEqual(len(ring), n_closed)
        sub = ring.subframes(["aggtrade"])
        self.assertIn("price_close", sub["aggtrade"].columns)
        # the close of the last closed bar is correct
        self.assertAlmostEqual(float(sub["aggtrade"]["price_close"].iloc[-1]), 50000.0 + (n_closed - 1))


if __name__ == "__main__":
    unittest.main()
