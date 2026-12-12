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

from analytics.equity_analysis import compute_equity_analysis  # noqa: E402

DAY_MS = 86_400_000
BASE_MS = 1_700_000_000_000  # fixed epoch (the day boundary does not matter, the diff normalizes it)


INITIAL_BALANCE = 10_000.0


def _write_session(tmpdir: str, *, net_bps, with_price=True):
    session = Path(tmpdir)
    # WALLET equity time series: baseline (initial) + equity after each trade.
    # equity = initial * (1 + cumsum(net_bps)/10000) -> equity_pct = cumsum(net_bps)/100.
    ts = [BASE_MS + i * DAY_MS for i in range(len(net_bps) + 1)]  # +1 baseline
    cum = 0.0
    equities = [INITIAL_BALANCE]
    for b in net_bps:
        cum += float(b)
        equities.append(INITIAL_BALANCE * (1.0 + cum / 10_000.0))
    pd.DataFrame({"timestamp": ts, "equity": equities}).to_parquet(
        session / "wallet_timeline.parquet", index=False
    )
    if with_price:
        n = len(net_bps)
        # close 100 -> 110 linear => the Buy & Hold return is exactly 10% (aligned on the trade points)
        closes = [100.0 + i * (10.0 / (n - 1)) for i in range(n)]
        price = pd.DataFrame({"timestamp": ts[1:], "close": closes})
        price.to_parquet(session / "price_series.parquet", index=False)
    return str(session)


class EquityAnalysisTests(unittest.TestCase):
    # Equity rises to a peak and stays low; final < peak => still underwater.
    NET_BPS = [50, 50, 50, -30, -30, -30, -30, 20, 20, 20, 20, 20]

    def test_benchmark_and_excess_match_independent_recompute(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = _write_session(tmp, net_bps=self.NET_BPS)
            out = compute_equity_analysis(session)
        m = out["metrics"]
        # Buy & Hold: (110/100 - 1) * 100 = 10.0
        self.assertAlmostEqual(m["benchmark_return_pct"], 10.0, places=6)
        total_return_pct = sum(self.NET_BPS) / 100.0  # 130 bps -> 1.30%
        self.assertAlmostEqual(out["points"][-1]["equity_pct"], total_return_pct, places=9)
        self.assertAlmostEqual(m["excess_return_pct"], total_return_pct - 10.0, places=6)
        # At the last point benchmark_pct must equal the last price ratio
        self.assertAlmostEqual(out["points"][-1]["benchmark_pct"], 10.0, places=4)

    def test_drawdown_duration_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = _write_session(tmp, net_bps=self.NET_BPS)
            out = compute_equity_analysis(session)
        m = out["metrics"]
        # Final equity is below the peak -> no recovery
        self.assertIsNone(m["recovery_days"])
        # Underwater from day 4 until the end (>=7 days)
        self.assertGreaterEqual(m["max_drawdown_duration_days"], 7)
        self.assertTrue(0.0 < m["time_underwater_pct"] <= 100.0)

    def test_risk_metrics_present_and_finite(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = _write_session(tmp, net_bps=self.NET_BPS)
            out = compute_equity_analysis(session)
        m = out["metrics"]
        for key in ("var_95_bps", "cvar_95_bps", "return_skew", "return_kurtosis", "ann_volatility_pct", "sharpe"):
            self.assertIn(key, m)
            self.assertIsNotNone(m[key])
            self.assertEqual(m[key], m[key])  # not NaN

    def test_no_price_series_still_produces_points_without_benchmark(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = _write_session(tmp, net_bps=self.NET_BPS, with_price=False)
            out = compute_equity_analysis(session)
        self.assertNotIn("benchmark_return_pct", out["metrics"])
        # baseline + each trade -> len(NET_BPS) + 1 points
        self.assertEqual(len(out["points"]), len(self.NET_BPS) + 1)
        self.assertTrue(all(p["benchmark_pct"] == 0.0 for p in out["points"]))

    def test_missing_or_empty_session_is_graceful(self):
        self.assertEqual(compute_equity_analysis(""), {"points": [], "metrics": {}})
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(compute_equity_analysis(tmp), {"points": [], "metrics": {}})


if __name__ == "__main__":
    unittest.main()
