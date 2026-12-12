"""metrics/markprice live bar <-> loader (base sub-frame) parity test.

The live `build_metrics_bar`/`build_markprice_bar` outputs must have the SAME schema and
values as the base sub-frame the forward pipeline puts into the ring buffer -- i.e. the
output of `_load_metrics_range` / `_load_markprice_range`.

Method: normalized parquet (the schema the loader reads) is written to a temporary directory,
read with the loader and compared to the live bar with assert_frame_equal (check_like -> column
order is free).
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

from live.live_aggregator import build_markprice_bar, build_metrics_bar  # noqa: E402
from market_data_paths import normalized_parquet_filename  # noqa: E402
from training.feature_plan_pipeline_runner import (  # noqa: E402
    METRICS_SOURCE_RENAME,
    FeaturePlanPipelineRunner,
)


SYMBOL = "BTCUSDT"
DATE_TOKEN = "2025-01-06"
DAY_START_MS = int(
    datetime.strptime(DATE_TOKEN, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000
)
TF_5M = 5 * 60 * 1000


def _runner_with_dirs(tmp: Path, *, metrics_dir=None, markprice_dir=None) -> FeaturePlanPipelineRunner:
    runner = FeaturePlanPipelineRunner()
    runner._timeframe = "5m"
    runner._bar_ms = TF_5M
    if metrics_dir is not None:
        runner._metrics_dir = metrics_dir
    if markprice_dir is not None:
        runner._markprice_dir = markprice_dir
    return runner


class MarkpriceBarParityTests(unittest.TestCase):
    def test_markprice_matches_loader(self):
        bar_open = DAY_START_MS + 36 * TF_5M
        mark, index, funding = 50125.5, 50090.25, 0.0001
        with tempfile.TemporaryDirectory() as tmp:
            mp_dir = Path(tmp) / "markprice"
            mp_dir.mkdir(parents=True, exist_ok=True)
            fname = normalized_parquet_filename(
                symbol=SYMBOL, source="markprice", timeframe="5m", date_token=DATE_TOKEN
            )
            ref_parquet = pd.DataFrame(
                {
                    "timestamp": pd.Series([bar_open], dtype="int64"),
                    "symbol": [SYMBOL],
                    "mark_price": pd.Series([mark], dtype="float64"),
                    "index_price": pd.Series([index], dtype="float64"),
                    "premium_price": pd.Series([mark - index], dtype="float64"),
                    "funding_rate": pd.Series([funding], dtype="float64"),
                }
            )
            ref_parquet.to_parquet(mp_dir / fname, index=False, engine="pyarrow")

            runner = _runner_with_dirs(Path(tmp), markprice_dir=mp_dir)
            ref = runner._load_markprice_range(
                symbol=SYMBOL,
                start_time_ms=bar_open,
                end_time_ms=bar_open + TF_5M,
                strict_required=True,
            )

        live = build_markprice_bar(
            mark_price=mark,
            index_price=index,
            funding_rate=funding,
            symbol=SYMBOL,
            bar_open_ms=bar_open,
            timeframe_ms=TF_5M,
        )
        pd.testing.assert_frame_equal(live, ref, check_like=True, check_dtype=True)


class MetricsBarParityTests(unittest.TestCase):
    def test_metrics_matches_loader(self):
        bar_open = DAY_START_MS + 48 * TF_5M
        raw_values = {
            "sum_open_interest": 12345.6,
            "sum_open_interest_value": 987654321.0,
            "count_toptrader_long_short_ratio": 1.85,
            "sum_toptrader_long_short_ratio": 2.10,
            "count_long_short_ratio": 1.42,
            "sum_taker_long_short_vol_ratio": 0.97,
        }
        with tempfile.TemporaryDirectory() as tmp:
            m_dir = Path(tmp) / "metrics"
            m_dir.mkdir(parents=True, exist_ok=True)
            fname = normalized_parquet_filename(
                symbol=SYMBOL, source="metrics", timeframe="5m", date_token=DATE_TOKEN
            )
            # The loader also accepts a "timestamp" column for timestamps (event_time is not required).
            cols = {"timestamp": pd.Series([bar_open], dtype="int64"), "symbol": [SYMBOL]}
            for raw_name in raw_values:
                cols[raw_name] = pd.Series([raw_values[raw_name]], dtype="float64")
            pd.DataFrame(cols).to_parquet(m_dir / fname, index=False, engine="pyarrow")

            runner = _runner_with_dirs(Path(tmp), metrics_dir=m_dir)
            ref = runner._load_metrics_range(
                symbol=SYMBOL,
                start_time_ms=bar_open,
                end_time_ms=bar_open + TF_5M,
                strict_required=True,
            )

        live = build_metrics_bar(
            raw_values=raw_values,
            symbol=SYMBOL,
            bar_open_ms=bar_open,
            timeframe_ms=TF_5M,
        )
        pd.testing.assert_frame_equal(live, ref, check_like=True, check_dtype=True)

    def test_metrics_renames_to_canonical(self):
        bar_open = DAY_START_MS + 12 * TF_5M
        live = build_metrics_bar(
            raw_values={"sum_open_interest": 1.0},
            symbol=SYMBOL,
            bar_open_ms=bar_open,
            timeframe_ms=TF_5M,
        )
        for out_name in METRICS_SOURCE_RENAME.values():
            self.assertIn(out_name, live.columns)
        self.assertEqual(float(live["metrics_sum_open_interest"].iloc[0]), 1.0)


if __name__ == "__main__":
    unittest.main()
