import json
import tempfile
import unittest
from pathlib import Path

from app.routes.runs import _load_campaign_payload


class CampaignPayloadParserTests(unittest.TestCase):
    def test_non_campaign_returns_flag_false(self):
        payload = _load_campaign_payload(artifact_paths={})
        self.assertFalse(bool(payload["is_campaign"]))
        self.assertEqual(payload["trials"], [])

    def test_campaign_payload_selects_successful_model(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir).resolve()
            runs_path = root / "runs.jsonl"
            best_models_path = root / "best_models.json"
            summary_path = root / "summary.json"
            pareto_path = root / "pareto_front.json"

            runs_rows = [
                {
                    "run_index": 1,
                    "trial_id": 11,
                    "status": "success",
                    "model_id": "model-a",
                    "gate_passed": False,
                    "gate_fail_reasons": ["low_trade_count"],
                    "rank_score": 0.55,
                    "baseline_mean_net_bps_all": 0.22,
                    "baseline_worst_fold_mean_net_bps_all": -0.8,
                    "baseline_trade_count": 310,
                },
                {
                    "run_index": 2,
                    "trial_id": 12,
                    "status": "failed",
                    "error": "boom",
                },
            ]
            runs_path.write_text(
                "\n".join(json.dumps(row, ensure_ascii=True) for row in runs_rows) + "\n",
                encoding="utf-8",
            )
            best_models_path.write_text(
                json.dumps({"models": [dict(runs_rows[0], rank=1)]}, ensure_ascii=True, indent=2) + "\n",
                encoding="utf-8",
            )
            summary_path.write_text(
                json.dumps(
                    {
                        "requested_runs": 3,
                        "attempted_runs": 2,
                        "successful_runs": 1,
                        "failed_runs": 1,
                        "gate_passed_count": 0,
                        "gate_failed_count": 1,
                        "best_model_count": 1,
                        "selected_model": dict(runs_rows[0], rank=1),
                    },
                    ensure_ascii=True,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            pareto_path.write_text(json.dumps({"models": []}, ensure_ascii=True) + "\n", encoding="utf-8")

            payload = _load_campaign_payload(
                artifact_paths={
                    "optimizer_runs": str(runs_path),
                    "optimizer_best_models": str(best_models_path),
                    "optimizer_summary": str(summary_path),
                    "optimizer_pareto": str(pareto_path),
                }
            )
            self.assertTrue(bool(payload["is_campaign"]))
            self.assertEqual(int(payload["requested_runs"]), 3)
            self.assertEqual(int(payload["attempted_runs"]), 2)
            self.assertEqual(int(payload["successful_runs"]), 1)
            self.assertEqual(int(payload["failed_runs"]), 1)
            self.assertEqual(str(payload["selected_model"]["model_id"]), "model-a")
            self.assertFalse(bool(payload["selected_model"]["gate_passed"]))
            self.assertEqual(payload["selected_model"]["gate_fail_reasons"], ["low_trade_count"])


if __name__ == "__main__":
    unittest.main()
