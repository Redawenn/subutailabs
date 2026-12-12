"""Execution contract invariant tests (permanent regression lock).

The user's synthetic checks are turned into permanent tests here:
- Staleness: missing execution bar -> no fill (guard), not a stale fill.
- Feasibility/degenerate: a position with an undetermined result at the end of the data -> no trade is produced; exit_ts > entry_ts always.
- Units: the future_return target is in bps; raw_difference is rejected at compile time.
- EV gate: a classification trade is blocked when EV_after_cost <= buffer and opened when > buffer.
"""

import asyncio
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

from paper_broker_runner import PaperBrokerRunner  # noqa: E402
from decision_runner import DecisionRunner  # noqa: E402
from services.shared_contracts.label_engine import LabelCompileError, compile_label_spec  # noqa: E402

BAR_MS = 60_000
BASE_MS = 1_700_000_000_000


def _write_klines(data_dir: Path, minutes, *, symbol="BTCUSDT"):
    """Writes OHLCV parquet for the given 1m indices (open=close=100, +/-0.3 high/low)."""
    rows = []
    for i in minutes:
        ts = BASE_MS + int(i) * BAR_MS
        rows.append(
            {
                "timestamp": ts,
                "symbol": symbol,
                "price_open": 100.0,
                "price_high": 100.3,
                "price_low": 99.7,
                "price_close": 100.0,
                "price_volume": 10.0,
            }
        )
    df = pd.DataFrame(rows)
    df.to_parquet(data_dir / f"{symbol}-klines-1m-2023-11-14.parquet", index=False)


async def _run_broker(*, minutes, decisions, tp_sl=None, end_minute=12):
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / "data"
        data_dir.mkdir()
        _write_klines(data_dir, minutes)
        runner = PaperBrokerRunner()
        setup = {
            "symbol": "BTCUSDT",
            "timeframe": "5m",
            "data_dir": str(data_dir),
            "artifact_root": str(Path(tmp) / "artifacts"),
            "session_id": "exec_contract",
            "initial_balance": 10_000.0,
            "equity_fraction": 0.10,
            "leverage": 1.0,
            "start_ts": BASE_MS,
            "end_ts": BASE_MS + end_minute * BAR_MS,
        }
        if tp_sl is not None:
            setup["tp_sl"] = tp_sl
        await runner.configure(setup)
        await runner.start()
        for dec in decisions:
            await runner.process_decision_payload(dec)
        await runner.stop()
        return {
            "trades": list(runner.trades_closed_records),
            "stale_guard_count": int(runner.stale_guard_count),
            "guarded_count": int(runner.guarded_count),
            "wallet_summary": runner.wallet.summary(),
            "wallet_timeline": list(runner.wallet.timeline),
        }


def _decision(ts_minute, *, action=1, holding_bars=1):
    return {
        "symbol": "BTCUSDT",
        "timestamp": BASE_MS + int(ts_minute) * BAR_MS,
        "action": int(action),
        "holding_bars": int(holding_bars),
        "fee_bps": 0.0,
        "spread_bps": 0.0,
        "slippage_bps": 0.0,
        "est_cost_bps": 0.0,
    }


class StalenessGateTests(unittest.TestCase):
    def test_missing_execution_bar_blocks_entry(self):
        # timeframe 5m: the decision at BASE is executed at i=5 (the next 5m bar). If i=5 is missing,
        # lookup_le returns an older bar (age>0) -> the stale fill is rejected, no trade.
        minutes = [i for i in range(0, 13) if i != 5]
        out = asyncio.run(_run_broker(minutes=minutes, decisions=[_decision(0, holding_bars=1)]))
        self.assertEqual(len(out["trades"]), 0)
        self.assertGreaterEqual(out["stale_guard_count"], 1)

    def test_exact_bar_allows_entry(self):
        # Control: i=5 exists + planned_exit (i=10) is in the data -> the trade opens, exit>entry.
        out = asyncio.run(_run_broker(minutes=list(range(0, 13)), decisions=[_decision(0, holding_bars=1)]))
        self.assertEqual(len(out["trades"]), 1)
        tr = out["trades"][0]
        self.assertEqual(tr["entry_ts"], BASE_MS + 5 * BAR_MS)
        self.assertGreater(int(tr["exit_ts"]), int(tr["entry_ts"]))


class FeasibilityTests(unittest.TestCase):
    def test_indeterminate_position_at_end_emits_no_trade(self):
        # Decision i=5 -> execution i=10 (exists). holding=5 (5m) -> planned_exit = i=35 (outside the data).
        # No tp_sl -> no barrier -> undetermined result at stop -> the position is dropped, no trade.
        out = asyncio.run(_run_broker(minutes=list(range(0, 13)), decisions=[_decision(5, holding_bars=5)]))
        self.assertEqual(len(out["trades"]), 0)

    def test_never_emits_exit_before_entry(self):
        # Various decisions; every produced trade must have exit_ts > entry_ts.
        decisions = [_decision(0, holding_bars=1), _decision(5, holding_bars=5)]
        out = asyncio.run(_run_broker(minutes=list(range(0, 13)), decisions=decisions))
        for tr in out["trades"]:
            self.assertGreater(int(tr["exit_ts"]), int(tr["entry_ts"]))


class WalletIntegrationTests(unittest.TestCase):
    def test_broker_uses_wallet_and_emits_summary(self):
        # Constant price (open=close=100), fee=0 -> the trade opens, gross=net=0 -> equity is preserved.
        out = asyncio.run(_run_broker(minutes=list(range(0, 13)), decisions=[_decision(0, holding_bars=1)]))
        self.assertEqual(len(out["trades"]), 1)
        ws = out["wallet_summary"]
        self.assertAlmostEqual(ws["initial_balance"], 10_000.0)
        self.assertAlmostEqual(ws["final_equity"], 10_000.0, places=6)
        self.assertFalse(ws["ruin"])
        # Wallet fields exist in the trade payload and are consistent (notional = 0.10*10000*1 = 1000).
        trade = out["trades"][0]
        self.assertAlmostEqual(float(trade["entry_notional_quote"]), 1_000.0, places=6)
        self.assertAlmostEqual(float(trade["equity_after"]), 10_000.0, places=6)
        # timeline: start snapshot + 1 close
        self.assertGreaterEqual(len(out["wallet_timeline"]), 2)


class UnitDisciplineTests(unittest.TestCase):
    def test_raw_difference_rejected_at_compile(self):
        with self.assertRaises(LabelCompileError):
            compile_label_spec(
                {
                    "objective": "future_return",
                    "output_format": "regression",
                    "return_type": "raw_difference",
                    "horizon_bars": 3,
                }
            )

    def test_future_return_target_unit_is_bps(self):
        compiled = compile_label_spec(
            {
                "objective": "future_return",
                "output_format": "regression",
                "return_type": "log_return",
                "horizon_bars": 3,
            }
        )
        self.assertEqual(compiled["canonical_label_spec"]["target_unit"], "bps")


class ClassificationEvGateTests(unittest.TestCase):
    def _configure(self, runner, *, fee_bps, extra_cost_bps, ev=None, min_confidence=0.5):
        with tempfile.TemporaryDirectory() as tmp_dir:
            model_dir = Path(tmp_dir) / "model_test"
            model_dir.mkdir(parents=True, exist_ok=True)
            (model_dir / "model_cls.lgb").write_text("dummy", encoding="utf-8")
            setup = {
                "model_artifact_dir": str(model_dir),
                "buffer_bps": 1.0,
                "min_edge_score": 0.5,
                "min_confidence": float(min_confidence),
                "unc_floor_bps": 1.0,
                "fee_bps": float(fee_bps),
                "spread_bps": float(extra_cost_bps),
                "slippage_bps": 0.0,
            }
            if ev:
                setup.update(ev)
            asyncio.run(runner.configure(setup))

    def _tp_sl_payload(self, confidence):
        return {
            "timestamp": BAR_MS,
            "symbol": "BTCUSDT",
            "label_objective": "long_tp_sl_outcome",
            "label_output_format": "binary_classification",
            "predicted_class": 1,
            "class_mapping": {"0": "sl_first_loss", "1": "tp_first_win"},
            "class_probabilities": {"1": float(confidence)},
            "target_horizon_bars": 3,
        }

    def _build(self, runner, payload):
        return runner._build_classification_decision_payload(
            payload=payload,
            event_data={},
            timestamp=BAR_MS,
            label_output_format=str(payload["label_output_format"]),
        )

    def test_tp_sl_blocked_when_ev_below_buffer(self):
        # cost=15, tp=30, sl=20. conf=0.6 -> EV = 0.6*30 - 0.4*20 - 15 = -5 <= buffer(1) -> blocked.
        runner = DecisionRunner()
        self._configure(runner, fee_bps=10.0, extra_cost_bps=5.0, ev={"ev_tp_bps": 30.0, "ev_sl_bps": 20.0})
        out = self._build(runner, self._tp_sl_payload(0.6))
        self.assertEqual(out["action"], 0)
        self.assertEqual(out["reason_code"], "blocked_ev")

    def test_tp_sl_allowed_when_ev_above_buffer(self):
        # conf=0.9 -> EV = 0.9*30 - 0.1*20 - 15 = 10 > buffer(1) -> the trade opens.
        runner = DecisionRunner()
        self._configure(runner, fee_bps=10.0, extra_cost_bps=5.0, ev={"ev_tp_bps": 30.0, "ev_sl_bps": 20.0})
        out = self._build(runner, self._tp_sl_payload(0.9))
        self.assertEqual(out["action"], 1)
        self.assertEqual(out["reason_code"], "classification_signal")
        self.assertGreater(float(out["ev_bps"]), 1.0)

    def test_ev_gate_disabled_when_params_absent(self):
        # Without EV parameters the gate is disabled -> trade even at low EV (confidence only).
        runner = DecisionRunner()
        self._configure(runner, fee_bps=10.0, extra_cost_bps=5.0, ev=None)
        out = self._build(runner, self._tp_sl_payload(0.9))
        self.assertEqual(out["action"], 1)
        self.assertIsNone(out["ev_bps"])

    def test_direction_blocked_when_threshold_below_cost(self):
        # direction long, threshold=20bps, cost=30 -> 20-30=-10 <= buffer(1) -> blocked.
        runner = DecisionRunner()
        self._configure(
            runner,
            fee_bps=20.0,
            extra_cost_bps=10.0,
            ev={"ev_upper_threshold_bps": 20.0, "ev_lower_threshold_bps": -20.0},
        )
        out = self._build(
            runner,
            {
                "timestamp": BAR_MS,
                "symbol": "BTCUSDT",
                "label_objective": "direction",
                "label_output_format": "three_class_classification",
                "predicted_class": 1,
                "class_mapping": {"-1": "short", "0": "neutral", "1": "long"},
                "class_probabilities": {"1": 0.9},
                "target_horizon_bars": 3,
            },
        )
        self.assertEqual(out["action"], 0)
        self.assertEqual(out["reason_code"], "blocked_ev")


if __name__ == "__main__":
    unittest.main()
