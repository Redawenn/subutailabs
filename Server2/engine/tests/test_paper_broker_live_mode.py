"""PaperBroker live_mode + append_quote_bar tests.

- live_mode=True: configure does NOT call _load_replay_data at start (no error even with an
  invalid data_dir); the quote index starts empty.
- append_quote_bar: produces the SAME _normalize_klines_dataframe + SymbolQuoteIndex path used
  by the backtest's _load_replay_data -> identical quote schema/values (parity). That is why the
  same normalize function is used as the reference.
"""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from paper_broker_runner import PaperBrokerRunner, SymbolQuoteIndex  # noqa: E402

SYMBOL = "BTCUSDT"
BASE_TS = 1_700_000_000_000


def _quote_1m_frame(n=10):
    rows = []
    for i in range(n):
        ts = BASE_TS + i * 60_000
        close = 50000.0 + i * 5.0
        rows.append(
            {
                "timestamp": ts,
                "symbol": SYMBOL,
                "price_open": close - 2.0,
                "price_high": close + 8.0,
                "price_low": close - 9.0,
                "price_close": close,
                "price_volume": 100.0 + i,
            }
        )
    return pd.DataFrame(rows)


def _configure_live(broker, tmp):
    return asyncio.run(
        broker.configure(
            {
                "live_mode": True,
                "symbol": SYMBOL,
                "timeframe": "5m",
                "artifact_root": str(tmp),
                "data_dir": str(Path(tmp) / "does-not-exist"),  # must not be used in live mode
                "start_ts": BASE_TS,
                "end_ts": BASE_TS + 365 * 24 * 60 * 60 * 1000,  # far future
                "force_close_on_stop": False,
            }
        )
    )


class LiveModeConfigureTests(unittest.TestCase):
    def test_live_mode_skips_replay_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            broker = PaperBrokerRunner()
            result = _configure_live(broker, tmp)
            # NO error despite the invalid data_dir; the quote index is empty.
            self.assertTrue(broker.live_mode)
            self.assertEqual(broker.quote_index_by_symbol, {})
            self.assertEqual(result["quote_symbols"], [])

    def test_append_quote_bar_requires_live_mode(self):
        broker = PaperBrokerRunner()
        # live_mode False without calling configure -> error
        with self.assertRaises(ValueError):
            broker.append_quote_bar(_quote_1m_frame())


class AppendQuoteBarParityTests(unittest.TestCase):
    def test_append_quote_bar_matches_normalize_index(self):
        frame = _quote_1m_frame(12)
        with tempfile.TemporaryDirectory() as tmp:
            broker = PaperBrokerRunner()
            _configure_live(broker, tmp)
            rows = broker.append_quote_bar(frame)
            self.assertEqual(rows, 12)
            self.assertIn(SYMBOL, broker.quote_index_by_symbol)
            live_idx = broker.quote_index_by_symbol[SYMBOL]

            # Reference: the internal logic of _load_replay_data (same normalize + index).
            ref_broker = PaperBrokerRunner()
            ref_broker.default_symbol = SYMBOL
            normalized = ref_broker._normalize_klines_dataframe(frame)
            ref_idx = SymbolQuoteIndex(normalized[normalized["symbol"] == SYMBOL])

        np.testing.assert_array_equal(live_idx.timestamps, ref_idx.timestamps)
        np.testing.assert_array_equal(live_idx.best_bid_px, ref_idx.best_bid_px)
        np.testing.assert_array_equal(live_idx.best_ask_px, ref_idx.best_ask_px)
        np.testing.assert_array_equal(live_idx.high_px, ref_idx.high_px)
        np.testing.assert_array_equal(live_idx.low_px, ref_idx.low_px)
        np.testing.assert_array_equal(live_idx.open_px, ref_idx.open_px)
        np.testing.assert_array_equal(live_idx.spread_bps, ref_idx.spread_bps)

    def test_append_quote_bar_lookup_and_growth(self):
        with tempfile.TemporaryDirectory() as tmp:
            broker = PaperBrokerRunner()
            _configure_live(broker, tmp)
            # The first 3 bars
            broker.append_quote_bar(_quote_1m_frame(3))
            idx = broker.quote_index_by_symbol[SYMBOL]
            q = idx.lookup_le(BASE_TS + 2 * 60_000)
            self.assertEqual(q.ts_ms, BASE_TS + 2 * 60_000)
            self.assertAlmostEqual(q.best_bid_px, 50010.0)
            # The window grows (new 1m bars) -> the index is updated
            broker.append_quote_bar(_quote_1m_frame(6))
            self.assertEqual(len(broker.quote_index_by_symbol[SYMBOL].timestamps), 6)


if __name__ == "__main__":
    unittest.main()
