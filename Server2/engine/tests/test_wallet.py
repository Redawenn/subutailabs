"""Wallet (balance) accounting tests.

Verified:
- equity_fraction sizing + compounding (equity_{t+1} = equity_t * (1 + f*L*r)).
- Leverage scales PnL (and indirectly equity) proportionally.
- Fees are deducted in quote; total_fees_quote accumulates.
- Ruin guard: equity <= 0 -> can_open False, notional 0, ruin_ts set.
- Correctness of the summary fields and timeline snapshots.
"""

import sys
import unittest
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wallet import Wallet  # noqa: E402


class WalletSizingTests(unittest.TestCase):
    def test_notional_equity_fraction_leverage(self):
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=1.0)
        self.assertAlmostEqual(w.notional_for_entry(), 1_000.0)
        w2 = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=3.0)
        self.assertAlmostEqual(w2.notional_for_entry(), 3_000.0)

    def test_compounding_grows_equity_geometrically(self):
        # +100 bps net (gross=100, cost=0) two consecutive trades; fraction=0.10, L=1.
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=1.0)
        n1 = w.notional_for_entry()
        self.assertAlmostEqual(n1, 1_000.0)
        r1 = w.record_close(gross_return_bps=100.0, realized_cost_bps=0.0, entry_notional=n1, ts_ms=1)
        # pnl = (100/10000)*1000 = 10 -> equity 10010
        self.assertAlmostEqual(r1["realized_pnl_quote"], 10.0)
        self.assertAlmostEqual(w.equity, 10_010.0)
        # the second notional comes from the current equity: 0.10*10010 = 1001 (compounding)
        n2 = w.notional_for_entry()
        self.assertAlmostEqual(n2, 1_001.0)
        w.record_close(gross_return_bps=100.0, realized_cost_bps=0.0, entry_notional=n2, ts_ms=2)
        # equity = 10010 * (1 + 0.10*1*0.01) = 10010 * 1.001 = 10020.01
        self.assertAlmostEqual(w.equity, 10_020.01, places=4)

    def test_leverage_scales_pnl(self):
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=3.0)
        n = w.notional_for_entry()  # 3000
        w.record_close(gross_return_bps=100.0, realized_cost_bps=0.0, entry_notional=n, ts_ms=1)
        # pnl = (100/10000)*3000 = 30
        self.assertAlmostEqual(w.equity, 10_030.0)

    def test_fees_deducted_in_quote(self):
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=1.0)
        n = w.notional_for_entry()  # 1000
        r = w.record_close(gross_return_bps=100.0, realized_cost_bps=20.0, entry_notional=n, ts_ms=1)
        # gross_pnl = 10, cost = (20/10000)*1000 = 2, net = 8
        self.assertAlmostEqual(r["gross_pnl_quote"], 10.0)
        self.assertAlmostEqual(r["fees_quote"], 2.0)
        self.assertAlmostEqual(r["realized_pnl_quote"], 8.0)
        self.assertAlmostEqual(w.equity, 10_008.0)
        self.assertAlmostEqual(w.total_fees_quote, 2.0)


class WalletRuinTests(unittest.TestCase):
    def test_ruin_blocks_further_entries(self):
        # initial 1000, fraction 1.0, leverage 10 -> notional 10000.
        w = Wallet(initial_balance=1_000.0, equity_fraction=1.0, leverage=10.0)
        n = w.notional_for_entry()
        self.assertAlmostEqual(n, 10_000.0)
        # -2000 bps (=-20%) * 10000 = -2000 -> equity = -1000 -> ruin.
        w.record_close(gross_return_bps=-2_000.0, realized_cost_bps=0.0, entry_notional=n, ts_ms=42)
        self.assertLessEqual(w.equity, 0.0)
        self.assertTrue(w.ruin)
        self.assertEqual(w.ruin_ts, 42)
        self.assertFalse(w.can_open())
        self.assertEqual(w.notional_for_entry(), 0.0)

    def test_drawdown_tracked_from_peak(self):
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.50, leverage=1.0)
        # +200 bps -> equity up
        w.record_close(gross_return_bps=200.0, realized_cost_bps=0.0, entry_notional=w.notional_for_entry(), ts_ms=1)
        peak = w.equity
        # -200 bps -> equity down
        w.record_close(gross_return_bps=-200.0, realized_cost_bps=0.0, entry_notional=w.notional_for_entry(), ts_ms=2)
        self.assertGreater(w.max_drawdown_quote, 0.0)
        self.assertGreater(w.max_drawdown_pct, 0.0)
        self.assertLess(w.equity, peak)


class WalletSummaryTests(unittest.TestCase):
    def test_summary_and_timeline(self):
        w = Wallet(initial_balance=10_000.0, equity_fraction=0.10, leverage=2.0)
        w.start(0)
        w.record_close(gross_return_bps=50.0, realized_cost_bps=10.0, entry_notional=w.notional_for_entry(), ts_ms=10)
        s = w.summary()
        self.assertAlmostEqual(s["initial_balance"], 10_000.0)
        self.assertAlmostEqual(s["configured_leverage"], 2.0)
        self.assertAlmostEqual(s["equity_fraction"], 0.10)
        self.assertEqual(s["ruin"], False)
        self.assertAlmostEqual(s["final_equity"], w.equity)
        self.assertAlmostEqual(s["total_return_pct"], (w.equity / 10_000.0 - 1.0) * 100.0)
        # timeline: start + 1 close = 2 snapshots
        self.assertEqual(len(w.timeline), 2)
        self.assertAlmostEqual(w.timeline[0]["equity"], 10_000.0)
        self.assertEqual(w.timeline[0]["timestamp"], 0)

    def test_invalid_params_rejected(self):
        with self.assertRaises(ValueError):
            Wallet(initial_balance=0.0, equity_fraction=0.10, leverage=1.0)
        with self.assertRaises(ValueError):
            Wallet(initial_balance=1_000.0, equity_fraction=1.5, leverage=1.0)
        with self.assertRaises(ValueError):
            Wallet(initial_balance=1_000.0, equity_fraction=0.10, leverage=0.5)


if __name__ == "__main__":
    unittest.main()
