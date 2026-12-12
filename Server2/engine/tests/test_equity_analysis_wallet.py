"""Tests that equity_analysis works from the WALLET equity source (compounding).

equity_pct = (equity/initial - 1)*100; the return series is geometric (level pct_change).
If wallet_timeline is missing, the trades_closed.equity_after fallback is used.
"""

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from analytics.equity_analysis import compute_equity_analysis, load_wallet_equity_frame  # noqa: E402

BASE_MS = 1_700_000_000_000


class EquityAnalysisWalletTests(unittest.TestCase):
    def test_equity_pct_from_wallet_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            rows = [
                {"timestamp": BASE_MS, "equity": 10_000.0},
                {"timestamp": BASE_MS + 3_600_000, "equity": 10_100.0},
                {"timestamp": BASE_MS + 7_200_000, "equity": 9_900.0},
            ]
            pd.DataFrame(rows).to_parquet(session / "wallet_timeline.parquet", index=False)

            out = compute_equity_analysis(str(session))
            points = out["points"]
            self.assertGreaterEqual(len(points), 3)
            # equity_pct = (equity/initial - 1)*100
            self.assertAlmostEqual(points[0]["equity_pct"], 0.0, places=6)
            self.assertAlmostEqual(points[-1]["equity_pct"], -1.0, places=6)
            # the peak fell from 10100 to 9900 -> the last drawdown is negative
            self.assertLess(points[-1]["drawdown_pct"], 0.0)

    def test_fallback_to_trades_closed_equity_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)
            trades = [
                {
                    "entry_ts": BASE_MS,
                    "exit_ts": BASE_MS + 60_000,
                    "equity_before": 10_000.0,
                    "equity_after": 10_050.0,
                    "realized_net_bps": 50.0,
                }
            ]
            pd.DataFrame(trades).to_parquet(session / "trades_closed.parquet", index=False)

            frame = load_wallet_equity_frame(str(session))
            self.assertIsNotNone(frame)
            # baseline (equity_before) + equity_after = 2 points
            self.assertEqual(len(frame), 2)
            self.assertAlmostEqual(float(frame["equity"].iloc[0]), 10_000.0)
            self.assertAlmostEqual(float(frame["equity"].iloc[-1]), 10_050.0)

    def test_empty_session_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = compute_equity_analysis(str(tmp))
            self.assertEqual(out["points"], [])
            self.assertEqual(out["metrics"], {})


if __name__ == "__main__":
    unittest.main()
