import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.models import RunEstimateProfileRequest
from app.routes.runs import _complexity_tier_from_score, _compute_estimated_run_profile


class RunEstimateProfileTests(unittest.TestCase):
    def test_optimizer_requires_max_runs_when_enabled(self):
        payload = {
            "dataset_id": str(uuid4()),
            "feature_set_id": str(uuid4()),
            "label_set_id": str(uuid4()),
            "model_id": str(uuid4()),
            "optimizer": {"enabled": True},
        }
        with self.assertRaises(ValidationError):
            RunEstimateProfileRequest.model_validate(payload)

    def test_complexity_tier_boundaries(self):
        self.assertEqual(_complexity_tier_from_score(34), "low")
        self.assertEqual(_complexity_tier_from_score(35), "medium")
        self.assertEqual(_complexity_tier_from_score(69), "medium")
        self.assertEqual(_complexity_tier_from_score(70), "high")

    def test_low_medium_high_profiles(self):
        low = _compute_estimated_run_profile(
            rows_total=2_000,
            feature_count=8,
            max_lookback_bars=24,
            validation_strategy="holdout",
            objective="regression",
            optimizer_enabled=False,
            optimizer_max_runs=None,
            shap_enabled=False,
        )
        medium = _compute_estimated_run_profile(
            rows_total=90_000,
            feature_count=50,
            max_lookback_bars=120,
            validation_strategy="walk_forward",
            objective="binary_classification",
            optimizer_enabled=False,
            optimizer_max_runs=None,
            shap_enabled=False,
        )
        high = _compute_estimated_run_profile(
            rows_total=1_800_000,
            feature_count=260,
            max_lookback_bars=1500,
            validation_strategy="walk_forward",
            objective="multiclass_classification",
            optimizer_enabled=True,
            optimizer_max_runs=20,
            shap_enabled=True,
        )

        self.assertEqual(low["complexity_tier"], "low")
        self.assertEqual(medium["complexity_tier"], "medium")
        self.assertEqual(high["complexity_tier"], "high")
        self.assertLess(low["estimated_runtime_min_minutes"], medium["estimated_runtime_min_minutes"])
        self.assertLess(medium["estimated_runtime_min_minutes"], high["estimated_runtime_min_minutes"])


if __name__ == "__main__":
    unittest.main()
