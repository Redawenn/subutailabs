import math
import tempfile
import asyncio
import sys
import unittest
from pathlib import Path


ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from decision_runner import DecisionRunner
from labeling import LabelBuilder, LabelingConfig
from training.model_training_runner import ModelTrainingRunner


BAR_MS = 5 * 60 * 1000


def _row(ts: int):
    return {"timestamp": ts, "symbol": "BTCUSDT", "feature_a": 1.0}


class LabelBuilderRuntimeTests(unittest.TestCase):
    def test_future_return_uses_configured_horizon_and_drops_missing_future(self):
        t0 = BAR_MS
        config = LabelingConfig.from_spec(
            {
                "objective": "future_return",
                "output_format": "regression",
                "price_source": "ohlcv.open",
                "horizon_bars": 2,
                "return_type": "log_return",
            }
        )
        rows, report, preview = LabelBuilder(config).build(
            feature_rows=[_row(t0), _row(t0 + BAR_MS)],
            # Parity: open[t+1] -> open[entry+horizon] (open-to-open). E=t0+BAR, X=t0+3BAR.
            source_by_minute={"price_open": {t0 + BAR_MS: 100.0, t0 + 3 * BAR_MS: 101.0}},
        )

        self.assertTrue(rows[0]["valid"])
        self.assertEqual(rows[1]["drop_reason"], "missing_future_price")
        self.assertAlmostEqual(rows[0]["label"], math.log(101.0 / 100.0) * 10_000.0)
        self.assertEqual(report["rows_usable"], 1)
        self.assertIn("target_stats", preview)

    def test_future_return_uses_dataset_timeframe_bar_ms_and_resolved_horizon(self):
        # 1h dataset: bar_ms = 3,600,000. The canonical horizon is in 5m-bar units
        # (e.g. 24 = 120 min) and the backend resolves it to 2 bars on 1h.
        bar_1h = 60 * 60 * 1000
        t0 = bar_1h
        config = LabelingConfig.from_spec(
            {
                "objective": "future_return",
                "output_format": "regression",
                "price_source": "ohlcv.open",
                "horizon_bars": 24,
                "return_type": "log_return",
            },
            timeframe="1h",
            resolved_horizon_bars=2,
        )
        self.assertEqual(config.bar_ms, bar_1h)
        self.assertEqual(config.horizon_bars, 2)
        rows, report, _ = LabelBuilder(config).build(
            feature_rows=[_row(t0)],
            # Parity: entry open[t0+bar_1h], exit open[entry+2*bar_1h] = t0 + 3*bar_1h (1h grid).
            source_by_minute={"price_open": {t0 + bar_1h: 100.0, t0 + 3 * bar_1h: 102.0}},
        )
        self.assertTrue(rows[0]["valid"])
        self.assertAlmostEqual(rows[0]["label"], math.log(102.0 / 100.0) * 10_000.0)
        self.assertEqual(report["rows_usable"], 1)
        self.assertEqual(rows[0]["primary_horizon_bars"], 2)

    def test_direction_three_class_labels_long_short_and_neutral(self):
        t0 = BAR_MS
        config = LabelingConfig.from_spec(
            {
                "objective": "direction",
                "direction_mode": "three_class",
                "horizon_bars": 1,
                "upper_threshold": 0.001,
                "lower_threshold": -0.001,
            }
        )
        rows, report, _ = LabelBuilder(config).build(
            feature_rows=[_row(t0), _row(t0 + BAR_MS), _row(t0 + 2 * BAR_MS)],
            # Parity: open[t+1] -> open[entry+horizon] (open-to-open).
            source_by_minute={
                "price_open": {
                    t0 + BAR_MS: 100.0,
                    t0 + 2 * BAR_MS: 101.0,
                    t0 + 3 * BAR_MS: 100.0,
                    t0 + 4 * BAR_MS: 100.0,
                }
            },
        )

        self.assertEqual([row["label"] for row in rows], [1, -1, 0])
        self.assertEqual(report["class_counts"], {"1": 1, "-1": 1, "0": 1})

    def test_long_tp_sl_handles_win_no_touch_drop_and_ambiguous_drop(self):
        t0 = BAR_MS
        base_spec = {
            "objective": "long_tp_sl_outcome",
            "output_format": "binary_classification",
            "horizon_bars": 1,
            "take_profit": {"value": 0.005},
            "stop_loss": {"value": 0.005},
            "no_touch_policy": "drop",
        }
        win_config = LabelingConfig.from_spec({**base_spec, "tie_break_policy": "conservative_sl_wins"})
        # Parity: entry open[t+1], window [entry, entry+horizon). horizon=1 -> only the
        # entry bar is scanned. row0 entry=t0+BAR (scan t0+BAR); row1 entry=t0+2BAR.
        win_rows, _, _ = LabelBuilder(win_config).build(
            feature_rows=[_row(t0), _row(t0 + BAR_MS)],
            source_by_minute={
                "price_open": {t0 + BAR_MS: 100.0, t0 + 2 * BAR_MS: 100.0},
                "price_high": {t0 + BAR_MS: 101.0, t0 + 2 * BAR_MS: 100.1},
                "price_low": {t0 + BAR_MS: 99.9, t0 + 2 * BAR_MS: 99.9},
            },
        )
        self.assertEqual(win_rows[0]["label"], 1)
        self.assertEqual(win_rows[1]["drop_reason"], "no_touch_dropped")

        drop_config = LabelingConfig.from_spec({**base_spec, "tie_break_policy": "drop_ambiguous"})
        drop_rows, _, _ = LabelBuilder(drop_config).build(
            feature_rows=[_row(t0)],
            source_by_minute={
                "price_open": {t0 + BAR_MS: 100.0},
                "price_high": {t0 + BAR_MS: 101.0},
                "price_low": {t0 + BAR_MS: 99.0},
            },
        )
        self.assertEqual(drop_rows[0]["drop_reason"], "ambiguous_dropped")

    def test_short_tp_sl_tp_first_is_positive_class(self):
        t0 = BAR_MS
        config = LabelingConfig.from_spec(
            {
                "objective": "short_tp_sl_outcome",
                "output_format": "binary_classification",
                "horizon_bars": 1,
                "take_profit": {"value": 0.005},
                "stop_loss": {"value": 0.005},
                "no_touch_policy": "drop",
                "tie_break_policy": "conservative_sl_wins",
            }
        )
        # Parity: entry open[t+1]=t0+BAR, window [entry, entry+1) -> only the entry bar is scanned.
        rows, _, _ = LabelBuilder(config).build(
            feature_rows=[_row(t0)],
            source_by_minute={
                "price_open": {t0 + BAR_MS: 100.0},
                "price_high": {t0 + BAR_MS: 100.1},
                "price_low": {t0 + BAR_MS: 99.0},
            },
        )

        self.assertEqual(rows[0]["label"], 1)
        self.assertEqual(rows[0]["hit_type"], "tp_first")


class DecisionClassificationMappingTests(unittest.TestCase):
    def _configure_runner(self, runner: DecisionRunner, *, fee_bps: float = 10.0, extra_cost_bps: float = 5.0):
        with tempfile.TemporaryDirectory() as tmp_dir:
            model_dir = Path(tmp_dir) / "model_test"
            model_dir.mkdir(parents=True, exist_ok=True)
            (model_dir / "model_cls.lgb").write_text("dummy", encoding="utf-8")
            result = asyncio.run(
                runner.configure(
                    {
                        "model_artifact_dir": str(model_dir),
                        "buffer_bps": 1.0,
                        "min_edge_score": 0.5,
                        "unc_floor_bps": 1.0,
                        "fee_bps": fee_bps,
                        "spread_bps": extra_cost_bps,
                        "slippage_bps": 0.0,
                    }
                )
            )
            self.assertEqual(result["decision_params_source"], "run_config")

    def test_configure_requires_explicit_decision_fields(self):
        runner = DecisionRunner()
        with tempfile.TemporaryDirectory() as tmp_dir:
            model_dir = Path(tmp_dir) / "model_test"
            model_dir.mkdir(parents=True, exist_ok=True)
            (model_dir / "model_cls.lgb").write_text("dummy", encoding="utf-8")
            with self.assertRaises(ValueError):
                asyncio.run(
                    runner.configure(
                        {
                            "model_artifact_dir": str(model_dir),
                            "buffer_bps": 1.0,
                            "min_edge_score": 0.5,
                            "unc_floor_bps": 1.0,
                            "fee_bps": 10.0,
                        }
                    )
                )

    def test_direction_binary_short_maps_positive_class_to_short(self):
        runner = DecisionRunner()
        self._configure_runner(runner)
        output = runner._build_classification_decision_payload(
            payload={
                "timestamp": BAR_MS,
                "symbol": "BTCUSDT",
                "label_objective": "direction",
                "label_output_format": "binary_classification",
                "predicted_class": 1,
                "class_mapping": {"0": "not_short", "1": "short"},
                "class_probabilities": {"1": 0.8},
                "target_horizon_bars": 3,
            },
            event_data={},
            timestamp=BAR_MS,
            label_output_format="binary_classification",
        )

        self.assertEqual(output["action"], -1)
        self.assertEqual(output["side"], "short")
        self.assertEqual(output["fee_bps"], 10.0)
        self.assertEqual(output["spread_bps"], 5.0)
        self.assertEqual(output["slippage_bps"], 0.0)
        self.assertEqual(output["est_cost_bps"], 15.0)

    def test_multi_class_tp_sl_uses_class_name_not_numeric_timeout(self):
        runner = DecisionRunner()
        self._configure_runner(runner, fee_bps=8.0, extra_cost_bps=2.0)
        timeout = runner._build_classification_decision_payload(
            payload={
                "timestamp": BAR_MS,
                "symbol": "BTCUSDT",
                "label_objective": "long_tp_sl_outcome",
                "label_output_format": "multi_class_classification",
                "predicted_class": 1,
                "class_mapping": {"0": "sl_first_loss", "1": "timeout", "2": "tp_first_win"},
                "class_probabilities": {"1": 0.7},
                "target_horizon_bars": 3,
            },
            event_data={},
            timestamp=BAR_MS,
            label_output_format="multi_class_classification",
        )
        take_profit = runner._build_classification_decision_payload(
            payload={
                "timestamp": BAR_MS,
                "symbol": "BTCUSDT",
                "label_objective": "long_tp_sl_outcome",
                "label_output_format": "multi_class_classification",
                "predicted_class": 2,
                "class_mapping": {"0": "sl_first_loss", "1": "timeout", "2": "tp_first_win"},
                "class_probabilities": {"2": 0.7},
                "target_horizon_bars": 3,
            },
            event_data={},
            timestamp=BAR_MS,
            label_output_format="multi_class_classification",
        )

        self.assertEqual(timeout["action"], 0)
        self.assertEqual(take_profit["action"], 1)
        self.assertEqual(take_profit["est_cost_bps"], 10.0)


class ModelTrainingPolicyTests(unittest.TestCase):
    def test_decision_policy_requires_required_fields(self):
        with self.assertRaises(ValueError):
            ModelTrainingRunner._resolve_decision_policy(
                {
                    "buffer_bps": 1.0,
                    "min_edge_score": 0.5,
                    "unc_floor_bps": 1.0,
                    "fee_bps": 10.0,
                }
            )

    def test_decision_policy_resolves_est_cost(self):
        payload = ModelTrainingRunner._resolve_decision_policy(
            {
                "buffer_bps": 1.5,
                "min_edge_score": 0.5,
                "unc_floor_bps": 2.0,
                "fee_bps": 9.0,
                "spread_bps": 3.0,
                "slippage_bps": 1.0,
            }
        )
        self.assertEqual(payload["fee_bps"], 9.0)
        self.assertEqual(payload["spread_bps"], 3.0)
        self.assertEqual(payload["slippage_bps"], 1.0)
        self.assertEqual(payload["est_cost_bps"], 13.0)


if __name__ == "__main__":
    unittest.main()
