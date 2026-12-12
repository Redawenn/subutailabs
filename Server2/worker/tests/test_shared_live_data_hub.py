import asyncio
import sys
import unittest
from pathlib import Path


SERVER2_ROOT = Path(__file__).resolve().parents[2]
if str(SERVER2_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER2_ROOT))

from worker.app.live.shared_live_data_hub import (  # noqa: E402
    METRICS_BASE_MS,
    SharedLiveDataHub,
    _SymbolState,
    _align_metrics_rows,
    _latest_markprice_for_bar,
    _metrics_for_bar,
)


SYMBOL = "BTCUSDT"
TF_5M = 5 * 60 * 1000
BAR_OPEN = METRICS_BASE_MS * 10_000


def _row(timestamp_ms, **values):
    return {"timestamp": int(timestamp_ms), **values}


class FakeMetricsFeed:
    def __init__(self, *, fail_top_pos=False):
        self.fail_top_pos = bool(fail_top_pos)
        self.old_ts = BAR_OPEN
        self.new_ts = BAR_OPEN + TF_5M

    async def fetch_open_interest_hist(self, **_kwargs):
        return [
            _row(self.old_ts, sumOpenInterest="10", sumOpenInterestValue="100"),
            _row(self.new_ts, sumOpenInterest="11", sumOpenInterestValue="110"),
        ]

    async def fetch_top_long_short_account_ratio(self, **_kwargs):
        return [
            _row(self.old_ts, longShortRatio="1.1"),
            _row(self.new_ts, longShortRatio="1.2"),
        ]

    async def fetch_top_long_short_position_ratio(self, **_kwargs):
        if self.fail_top_pos:
            raise RuntimeError("top position unavailable")
        return [
            _row(self.old_ts, longShortRatio="2.1"),
            _row(self.new_ts, longShortRatio="2.2"),
        ]

    async def fetch_global_long_short_account_ratio(self, **_kwargs):
        return [
            _row(self.old_ts, longShortRatio="0.9"),
            _row(self.new_ts, longShortRatio="1.0"),
        ]

    async def fetch_taker_long_short_ratio(self, **_kwargs):
        return [
            _row(self.old_ts, buySellRatio="0.7"),
            _row(self.new_ts, buySellRatio="0.8"),
        ]


class MetricsAlignmentTests(unittest.TestCase):
    def test_align_metrics_rows_uses_latest_common_timestamp(self):
        old_ts = BAR_OPEN
        new_ts = BAR_OPEN + TF_5M
        aligned = _align_metrics_rows(
            {
                "oi": [_row(old_ts, x=1), _row(new_ts, x=2)],
                "top_acc": [_row(new_ts, x=3)],
                "top_pos": [_row(old_ts, x=4), _row(new_ts, x=5)],
                "glob": [_row(new_ts, x=6)],
                "taker": [_row(old_ts, x=7), _row(new_ts, x=8)],
            }
        )

        self.assertIsNotNone(aligned)
        self.assertEqual(aligned["timestamp_ms"], new_ts)
        self.assertEqual(aligned["top_pos"]["x"], 5)

    def test_align_metrics_rows_rejects_mixed_timestamps(self):
        old_ts = BAR_OPEN
        new_ts = BAR_OPEN + TF_5M
        aligned = _align_metrics_rows(
            {
                "oi": [_row(new_ts)],
                "top_acc": [_row(old_ts)],
                "top_pos": [_row(old_ts)],
                "glob": [_row(old_ts)],
                "taker": [_row(old_ts)],
            }
        )

        self.assertIsNone(aligned)

    def test_fetch_metrics_canonical_does_not_fallback_position_ratio(self):
        hub = SharedLiveDataHub(feed=FakeMetricsFeed(fail_top_pos=True))

        with self.assertRaises(RuntimeError):
            asyncio.run(hub._fetch_metrics_canonical(SYMBOL))

    def test_fetch_metrics_canonical_maps_aligned_values(self):
        hub = SharedLiveDataHub(feed=FakeMetricsFeed())

        out = asyncio.run(hub._fetch_metrics_canonical(SYMBOL))

        self.assertEqual(int(out["_timestamp_ms"]), BAR_OPEN + TF_5M)
        self.assertEqual(out["sum_open_interest"], 11.0)
        self.assertEqual(out["sum_open_interest_value"], 110.0)
        self.assertEqual(out["count_toptrader_long_short_ratio"], 1.2)
        self.assertEqual(out["sum_toptrader_long_short_ratio"], 2.2)
        self.assertEqual(out["count_long_short_ratio"], 1.0)
        self.assertEqual(out["sum_taker_long_short_vol_ratio"], 0.8)

    def test_metrics_for_bar_requires_fresh_tf_aligned_timestamp(self):
        state = _SymbolState(max_window_ms=TF_5M)
        state.last_metrics = {"_timestamp_ms": float(BAR_OPEN - TF_5M)}
        self.assertIsNone(_metrics_for_bar(state, bar_open=BAR_OPEN, tf_ms=TF_5M))

        state.last_metrics = {"_timestamp_ms": float(BAR_OPEN + TF_5M // 2)}
        self.assertIsNone(_metrics_for_bar(state, bar_open=BAR_OPEN, tf_ms=TF_5M))

        state.last_metrics = {"_timestamp_ms": float(BAR_OPEN + TF_5M)}
        self.assertIs(state.last_metrics, _metrics_for_bar(state, bar_open=BAR_OPEN, tf_ms=TF_5M))


class MarkpriceFreshnessTests(unittest.TestCase):
    def test_latest_markprice_rejects_stale_rows_and_skips_future_rows(self):
        state = _SymbolState(max_window_ms=TF_5M * 4)
        state.markprices.append(
            {"event_time_ms": BAR_OPEN - 1, "mark": 1.0, "index": 1.0, "funding": 0.0}
        )
        self.assertIsNone(_latest_markprice_for_bar(state, bar_open=BAR_OPEN, tf_ms=TF_5M))

        state.markprices.clear()
        in_bar = {"event_time_ms": BAR_OPEN + TF_5M - 1, "mark": 2.0, "index": 1.5, "funding": 0.1}
        future = {"event_time_ms": BAR_OPEN + TF_5M + 1, "mark": 3.0, "index": 2.5, "funding": 0.2}
        state.markprices.append(in_bar)
        state.markprices.append(future)

        self.assertIs(in_bar, _latest_markprice_for_bar(state, bar_open=BAR_OPEN, tf_ms=TF_5M))

    def test_build_group_rows_uses_fresh_markprice_sample(self):
        hub = SharedLiveDataHub(feed=FakeMetricsFeed())
        state = _SymbolState(max_window_ms=TF_5M * 4)
        state.markprices.append(
            {
                "event_time_ms": BAR_OPEN + TF_5M - 1,
                "mark": 50100.0,
                "index": 50090.0,
                "funding": 0.0001,
            }
        )

        group_rows = hub._build_group_rows(SYMBOL, state, BAR_OPEN, TF_5M, {"markprice"})

        self.assertIn("markprice", group_rows)
        self.assertEqual(float(group_rows["markprice"]["mark_price"].iloc[0]), 50100.0)


if __name__ == "__main__":
    unittest.main()
