import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd


ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from training import feature_plan_pipeline_runner as pipeline_module
from training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner


BAR_MS = 5 * 60 * 1000


class FeaturePlanPipelineRunnerBacktestTests(unittest.TestCase):
    def test_backtest_profile_does_not_compile_empty_label_spec(self):
        runner = FeaturePlanPipelineRunner()
        base_frame = pd.DataFrame(
            [
                {
                    "timestamp": BAR_MS,
                    "symbol": "BTCUSDT",
                    "price_close": 100.0,
                }
            ]
        )
        features_frame = pd.DataFrame(
            [
                {
                    "timestamp": BAR_MS,
                    "symbol": "BTCUSDT",
                    "feature_a": 1.0,
                }
            ]
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            artifact_root = Path(tmp_dir).resolve()
            artifact_paths = {
                "artifact_dir": str(artifact_root),
                "features_parquet": str((artifact_root / "features_5m.parquet").resolve()),
                "run_summary_json": str((artifact_root / "run_summary.json").resolve()),
            }

            async def _run_case():
                with (
                    patch.object(runner, "_parse_date_to_timestamp_ms", side_effect=[BAR_MS, BAR_MS * 2]),
                    patch.object(runner, "_load_base_range", return_value=base_frame),
                    patch.object(runner, "_prepare_dataset_artifacts", return_value=artifact_paths),
                    patch.object(runner, "_write_json"),
                    patch.object(pd.DataFrame, "to_parquet"),
                    patch.object(pipeline_module, "evaluate_feature_plan_frame", return_value=(features_frame, 0)),
                    patch.object(
                        pipeline_module.LabelingConfig,
                        "from_spec",
                        side_effect=AssertionError("LabelingConfig.from_spec should not run for backtest profile"),
                    ),
                ):
                    return await runner.run(
                        {
                            "symbol": "BTCUSDT",
                            "start_date": "06.01.2026",
                            "end_date": "07.01.2026",
                            "artifact_profile": "backtest",
                            "feature_plan": {"cards": []},
                            "feature_columns": ["feature_a"],
                            "label_spec": {},
                            "canonical_plan_hash": "test-plan-hash",
                        }
                    )

            result = asyncio.run(_run_case())

        self.assertEqual(result["artifact_profile"], "backtest")
        self.assertEqual(result["rows_written"], 1)
        self.assertEqual(result["labeled_rows"], 0)


class CollectSourceFieldsTests(unittest.TestCase):
    """The required source fields of builtin (talib) cards must be carried to the loader; in particular
    volume indicators (MFI/OBV/ADOSC) need price_volume, otherwise they fail at runtime."""

    def _collect(self, cards):
        return pipeline_module._collect_feature_plan_source_fields({"cards": cards})

    def test_mfi_requires_price_volume(self):
        fields = self._collect([{"kind": "builtin", "builtin_key": "mfi"}])
        for col in ("price_high", "price_low", "price_close", "price_volume"):
            self.assertIn(col, fields)

    def test_obv_and_adosc_require_price_volume(self):
        obv = self._collect([{"kind": "builtin", "builtin_key": "obv"}])
        self.assertIn("price_volume", obv)
        self.assertIn("price_close", obv)
        adosc = self._collect([{"kind": "builtin", "builtin_key": "adosc"}])
        self.assertIn("price_volume", adosc)

    def test_non_volume_builtin_has_no_price_volume(self):
        rsi = self._collect([{"kind": "builtin", "builtin_key": "rsi"}])
        self.assertIn("price_close", rsi)
        self.assertNotIn("price_volume", rsi)

    def test_custom_source_nodes_still_collected(self):
        cards = [{"kind": "custom", "nodes": [{"type": "source", "source": "taker_buy_base"}]}]
        self.assertEqual(self._collect(cards), ["taker_buy_base"])

