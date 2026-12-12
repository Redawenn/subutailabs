"""LiveBarRing/LiveQuoteRing FIFO logic + base_frame parity proof.

Critical test: the base_frame built from the ring buffer (_assemble_base_frame) and the
base_frame built from disk (_load_base_range) must be bit-identical for the SAME aggtrade data.
This is the base-frame level proof that the forward pipeline's feature input is identical to
the backtest's.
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
        events.append(
            {
                "a": agg_id,
                "p": round(float(50000.0 + rng.normal(0, 20)), 2),
                "q": round(float(abs(rng.normal(0.5, 0.2)) + 1e-3), 4),
                "f": tid,
                "l": tid,
                "T": int(bar_open_ms + int(offsets[k])),
                "m": bool(rng.integers(0, 2)),
            }
        )
        agg_id += 1
        tid += 1
    return events


class RingFifoTests(unittest.TestCase):
    def test_bar_ring_fifo_eviction(self):
        ring = LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=3)
        for i in range(5):
            ts = DAY_START_MS + i * TF_5M
            df = pd.DataFrame({"timestamp": [ts], "symbol": [SYMBOL], "price_close": [float(i)]})
            ring.append_bar(timestamp=ts, group_rows={"aggtrade": df})
        self.assertEqual(len(ring), 3)
        first, end = ring.bounds()
        self.assertEqual(first, DAY_START_MS + 2 * TF_5M)   # the first 2 were dropped
        self.assertEqual(end, DAY_START_MS + 5 * TF_5M)

    def test_bar_ring_idempotent_same_ts(self):
        ring = LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=5)
        ts = DAY_START_MS
        ring.append_bar(timestamp=ts, group_rows={"aggtrade": pd.DataFrame({"timestamp": [ts], "symbol": [SYMBOL], "price_close": [1.0]})})
        ring.append_bar(timestamp=ts, group_rows={"aggtrade": pd.DataFrame({"timestamp": [ts], "symbol": [SYMBOL], "price_close": [2.0]})})
        self.assertEqual(len(ring), 1)
        sub = ring.subframes(["aggtrade"])
        self.assertEqual(float(sub["aggtrade"]["price_close"].iloc[0]), 2.0)

    def test_quote_ring(self):
        q = LiveQuoteRing(symbol=SYMBOL, maxlen=2)
        for i in range(3):
            ts = DAY_START_MS + i * 60_000
            q.append_1m(pd.DataFrame({
                "timestamp": [ts], "symbol": [SYMBOL],
                "price_open": [1.0], "price_high": [2.0], "price_low": [0.5], "price_close": [1.5], "price_volume": [10.0],
            }))
        self.assertEqual(len(q), 2)
        self.assertEqual(q.last_timestamp(), DAY_START_MS + 2 * 60_000)
        self.assertEqual(len(q.frame()), 2)


class BaseFrameParityTests(unittest.TestCase):
    def test_ring_assemble_equals_disk_load_base_range(self):
        n_bars = 6
        requested_fields = ["price_close", "price_volume", "vwap"]
        bars = []
        ring = LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=64)
        agg_cursor = 1
        for i in range(n_bars):
            bar_open = DAY_START_MS + (20 + i) * TF_5M
            events = _gen_bar_events(bar_open_ms=bar_open, n=120 + i, seed=500 + i, first_agg_id=agg_cursor)
            agg_cursor += 200
            bar = build_aggtrade_bar(events=events, symbol=SYMBOL, bar_open_ms=bar_open, timeframe_ms=TF_5M)
            bars.append(bar)
            ring.append_bar(timestamp=bar_open, group_rows={"aggtrade": bar})

        start = DAY_START_MS + 20 * TF_5M
        end = DAY_START_MS + (20 + n_bars) * TF_5M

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
                symbol=SYMBOL,
                start_time_ms=start,
                end_time_ms=end,
                requested_source_fields=requested_fields,
                include_builtin_price=False,
            )

            required_fields, required_groups = runner._resolve_required_source_groups(
                requested_source_fields=requested_fields, include_builtin_price=False
            )
            time_grid = runner._build_time_grid_frame(symbol=SYMBOL, start_time_ms=start, end_time_ms=end)
            ring_base = runner._assemble_base_frame(
                time_grid=time_grid,
                sub_frames=ring.subframes(required_groups),
                required_fields=required_fields,
                required_groups=required_groups,
            )

        pd.testing.assert_frame_equal(ring_base, disk_base, check_dtype=True, check_exact=True)


if __name__ == "__main__":
    unittest.main()
