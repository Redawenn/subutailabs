import sys
import unittest
from pathlib import Path

import numpy as np

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from training.model_utils.shap_ops import _feature_direction_corr, _top_mean_abs_features  # noqa: E402


class DirectionCorrTests(unittest.TestCase):
    def test_positive_and_negative_direction(self):
        fv = np.linspace(-1.0, 1.0, 50)
        self.assertAlmostEqual(_feature_direction_corr(fv, 2.0 * fv), 1.0, places=6)
        self.assertAlmostEqual(_feature_direction_corr(fv, -3.0 * fv), -1.0, places=6)

    def test_constant_returns_none(self):
        fv = np.ones(20)
        self.assertIsNone(_feature_direction_corr(fv, np.linspace(0, 1, 20)))

    def test_insufficient_data_returns_none(self):
        self.assertIsNone(_feature_direction_corr(np.array([1.0, 2.0]), np.array([1.0, 2.0])))


class TopFeaturesDirectionTests(unittest.TestCase):
    def test_top_features_include_signed_and_direction(self):
        rng = np.random.default_rng(0)
        n = 100
        x = rng.normal(size=(n, 3))
        # feature 0: SHAP correlates with the feature in the positive direction; feature 1: negative; feature 2: weak
        shap = np.column_stack([
            1.0 * x[:, 0],          # positive direction
            -1.0 * x[:, 1],         # negative direction
            0.01 * rng.normal(size=n),
        ])
        rows = _top_mean_abs_features(
            shap_values=shap, feature_columns=["f0", "f1", "f2"], feature_matrix=x
        )
        by_feature = {r["feature"]: r for r in rows}
        self.assertGreater(by_feature["f0"]["direction_corr"], 0.9)
        self.assertLess(by_feature["f1"]["direction_corr"], -0.9)
        # the signed_mean_shap field exists (SHAP is mean-centered, the value is present)
        self.assertIn("signed_mean_shap", by_feature["f0"])
        # The two strongest features (f0,f1) have a higher mean|SHAP| than f2
        self.assertLess(by_feature["f2"]["mean_abs_shap"], by_feature["f0"]["mean_abs_shap"])


if __name__ == "__main__":
    unittest.main()
