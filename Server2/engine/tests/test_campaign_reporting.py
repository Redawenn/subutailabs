import tempfile
import unittest
import sys
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from optimizer.reporting import build_best_models, build_optimization_history, finalize_campaign_outputs


class OptimizationHistoryTests(unittest.TestCase):
    def test_best_so_far_is_monotonic_and_skips_failed(self):
        records = [
            {"run_index": 1, "trial_id": 0, "status": "success", "baseline_mean_net_bps_all": 0.10},
            {"run_index": 2, "trial_id": 1, "status": "failed", "baseline_mean_net_bps_all": 0.99},
            {"run_index": 3, "trial_id": 2, "status": "success", "baseline_mean_net_bps_all": 0.05},
            {"run_index": 4, "trial_id": 3, "status": "success", "baseline_mean_net_bps_all": 0.30},
        ]
        history = build_optimization_history(records)
        # failed trials are skipped
        self.assertEqual([h["trial_id"] for h in history], [0, 2, 3])
        # best_so_far increases monotonically
        best = [h["best_so_far"] for h in history]
        self.assertEqual(best, sorted(best))
        self.assertAlmostEqual(best[-1], 0.30)
        self.assertAlmostEqual(history[1]["best_so_far"], 0.10)  # after 0.05 arrives the best is still 0.10

    def test_empty_when_no_success(self):
        self.assertEqual(build_optimization_history([{"status": "failed"}]), [])


class CampaignReportingTests(unittest.TestCase):
    def test_best_models_include_successful_gate_fail_rows(self):
        rows = [
            {
                "run_index": 1,
                "status": "success",
                "model_id": "model-pass",
                "artifact_dir": "/tmp/model-pass",
                "gate_passed": True,
                "baseline_mean_net_bps_all": 0.20,
                "baseline_worst_fold_mean_net_bps_all": -0.6,
                "baseline_p1_5_mean_net_bps_all": 0.12,
                "baseline_trade_count": 210,
            },
            {
                "run_index": 2,
                "status": "success",
                "model_id": "model-fail",
                "artifact_dir": "/tmp/model-fail",
                "gate_passed": False,
                "baseline_mean_net_bps_all": 0.21,
                "baseline_worst_fold_mean_net_bps_all": -0.5,
                "baseline_p1_5_mean_net_bps_all": 0.13,
                "baseline_trade_count": 220,
            },
        ]
        ranked = build_best_models(rows)
        self.assertEqual(len(ranked), 2)
        model_ids = {str(row["model_id"]) for row in ranked}
        self.assertIn("model-pass", model_ids)
        self.assertIn("model-fail", model_ids)

    def test_finalize_outputs_sets_selected_model(self):
        run_records = [
            {
                "run_index": 1,
                "status": "success",
                "model_id": "model-a",
                "artifact_dir": "/tmp/model-a",
                "gate_passed": False,
                "baseline_mean_net_bps_all": 0.20,
                "baseline_worst_fold_mean_net_bps_all": -0.4,
                "baseline_p1_5_mean_net_bps_all": 0.11,
                "baseline_trade_count": 250,
            }
        ]
        with tempfile.TemporaryDirectory() as tmp_dir:
            outputs = finalize_campaign_outputs(
                campaign_dir=Path(tmp_dir).resolve(),
                campaign_config={"campaign_id": "campaign_test", "optimizer": {"max_runs": 4}},
                run_records=run_records,
                pareto_front=[],
            )
        self.assertIsNotNone(outputs.get("selected_model"))
        self.assertEqual(str(outputs["selected_model"]["model_id"]), "model-a")
        self.assertEqual(int(outputs["summary"]["requested_runs"]), 4)
        self.assertEqual(int(outputs["summary"]["successful_runs"]), 1)


if __name__ == "__main__":
    unittest.main()
