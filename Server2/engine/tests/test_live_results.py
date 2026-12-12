"""Pure unit tests for live_results.build_live_summary / headline_metrics.

- Performance metrics + wallet + equity metrics are merged correctly.
- sharpe/sortino/calmar are taken from equity_metrics (compounding) first when available.
- NaN / missing fields fall back to safe defaults.
- The headline scalars match the DB columns.
"""

import math
import sys
import unittest
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from live.live_results import build_live_summary, headline_metrics  # noqa: E402


PERF = {
    "total_trades": 10,
    "win_trades": 6,
    "loss_trades": 4,
    "flat_trades": 0,
    "long_trades": 7,
    "short_trades": 3,
    "win_rate_pct": 60.0,
    "avg_gross_bps": 15.0,
    "avg_net_bps": 11.0,
    "expectancy_bps": 11.0,
    "cumulative_net_bps": 110.0,
    "profit_factor": 1.8,
    "sharpe": 0.5,        # trade-based (fallback when there is no equity)
    "sortino": 0.6,
    "calmar": 0.4,
    "max_drawdown_bps": 42.0,
    "max_drawdown_quote": 33.0,
    "net_pnl_quote": 250.0,
    "gross_pnl_quote": 300.0,
    "best_trade_bps": 80.0,
    "worst_trade_bps": -55.0,
}
WALLET = {
    "initial_balance": 1000.0,
    "final_equity": 1250.0,
    "total_return_pct": 25.0,
    "realized_pnl_quote": 250.0,
    "max_drawdown_quote": 33.0,
    "max_drawdown_pct": 3.1,
}
EQUITY = {"sharpe": 1.4, "sortino": 1.9, "calmar": 0.95, "ann_return_pct": 30.0}


class BuildLiveSummaryTests(unittest.TestCase):
    def test_merges_and_prefers_equity_risk_metrics(self):
        s = build_live_summary(
            performance_metrics=PERF, wallet_summary=WALLET, equity_metrics=EQUITY,
            symbol="BTCUSDT", timeframe="5m",
            started_at_ms=1_000, stopped_at_ms=1_000 + 3600_000,
            duration_seconds=3600, stop_reason="manual",
        )
        # equity takes priority
        self.assertEqual(s["sharpe"], 1.4)
        self.assertEqual(s["sortino"], 1.9)
        self.assertEqual(s["calmar"], 0.95)
        # trade metrics come from perf
        self.assertEqual(s["trade_count"], 10)
        self.assertEqual(s["win_rate_pct"], 60.0)
        self.assertEqual(s["cumulative_net_bps"], 110.0)
        # wallet
        self.assertEqual(s["final_equity"], 1250.0)
        self.assertEqual(s["total_return_pct"], 25.0)
        self.assertEqual(s["wallet"]["initial_balance"], 1000.0)
        # meta
        self.assertEqual(s["mode"], "live")
        self.assertEqual(s["stop_reason"], "manual")
        self.assertEqual(s["duration_seconds"], 3600)
        self.assertEqual(s["symbol"], "BTCUSDT")

    def test_falls_back_to_perf_when_no_equity_metrics(self):
        s = build_live_summary(
            performance_metrics=PERF, wallet_summary=WALLET, equity_metrics={},
            symbol="ETHUSDT", timeframe="15m", duration_seconds=0, stop_reason="duration_limit",
        )
        self.assertEqual(s["sharpe"], 0.5)
        self.assertEqual(s["sortino"], 0.6)
        self.assertEqual(s["calmar"], 0.4)
        self.assertEqual(s["stop_reason"], "duration_limit")

    def test_nan_and_missing_safe(self):
        perf = {"total_trades": 0, "win_rate_pct": float("nan"), "avg_net_bps": None}
        s = build_live_summary(
            performance_metrics=perf, wallet_summary={}, equity_metrics=None,
            symbol="BTCUSDT", timeframe="5m", duration_seconds=10, stop_reason=None,
        )
        self.assertEqual(s["trade_count"], 0)
        self.assertEqual(s["win_rate_pct"], 0.0)  # NaN -> default
        self.assertEqual(s["avg_net_bps"], 0.0)   # None -> default
        self.assertIsNone(s["sharpe"])            # not available from any source
        self.assertIsNone(s["stop_reason"])
        self.assertFalse(math.isnan(s["win_rate_pct"]))

    def test_headline_metrics_scalars(self):
        s = build_live_summary(
            performance_metrics=PERF, wallet_summary=WALLET, equity_metrics=EQUITY,
            symbol="BTCUSDT", timeframe="5m", duration_seconds=3600, stop_reason="manual",
        )
        h = headline_metrics(s)
        self.assertEqual(h["trade_count"], 10)
        self.assertEqual(h["win_rate_pct"], 60.0)
        self.assertEqual(h["net_pnl_quote"], 250.0)
        self.assertEqual(h["sharpe"], 1.4)
        self.assertEqual(h["final_equity"], 1250.0)
        self.assertEqual(h["total_return_pct"], 25.0)
        self.assertEqual(h["max_drawdown_bps"], 42.0)


if __name__ == "__main__":
    unittest.main()
