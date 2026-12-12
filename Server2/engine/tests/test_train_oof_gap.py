import sys
import unittest
from pathlib import Path

import numpy as np

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from sklearn.linear_model import LinearRegression  # noqa: E402
from sklearn.tree import DecisionTreeRegressor  # noqa: E402

from training.model_utils.metrics_ops import (  # noqa: E402
    _build_oof_vs_train_gap,
    _weighted_mean,
    train_oof_and_metrics,
)


def _two_folds(n: int):
    half = n // 2
    idx = np.arange(n)
    return [(idx[:half], idx[half:]), (idx[half:], idx[:half])]


class PureGapHelpersTests(unittest.TestCase):
    def test_weighted_mean_skips_none_and_weights(self):
        self.assertAlmostEqual(_weighted_mean([(1.0, 1.0), (3.0, 1.0)]), 2.0)
        self.assertAlmostEqual(_weighted_mean([(1.0, 1.0), (3.0, 3.0)]), 2.5)
        self.assertIsNone(_weighted_mean([(None, 1.0), (None, 2.0)]))

    def test_gap_sign_conventions(self):
        # For error metrics gap = OOF - train (positive if OOF is worse)
        oof = {"mae_bps": 10.0, "rmse_bps": 12.0, "directional_accuracy": 0.55, "ic_spearman": 0.10}
        train = {"mae_bps": 2.0, "rmse_bps": 3.0, "directional_accuracy": 0.95, "ic_spearman": 0.80}
        gap = _build_oof_vs_train_gap(oof, train)
        self.assertAlmostEqual(gap["mae_bps"], 8.0)   # 10 - 2
        self.assertAlmostEqual(gap["rmse_bps"], 9.0)  # 12 - 3
        # For accuracy metrics gap = train - OOF (positive if train is better)
        self.assertAlmostEqual(gap["directional_accuracy"], 0.40)  # 0.95 - 0.55
        self.assertAlmostEqual(gap["ic_spearman"], 0.70)           # 0.80 - 0.10


class TrainOofGapIntegrationTests(unittest.TestCase):
    def test_overfit_model_shows_large_positive_mae_gap(self):
        rng = np.random.default_rng(7)
        n = 240
        x = rng.normal(size=(n, 6))
        y = rng.normal(size=n) * 10.0  # pure noise: memorizable but not generalizable
        out = train_oof_and_metrics(
            x=x, y=y,
            sample_weight=np.ones(n),
            est_cost=np.zeros(n),
            folds=_two_folds(n),
            model_factory=lambda **_: DecisionTreeRegressor(random_state=0),
            decision_buffer_bps=1.0,
        )
        overall = out[3]
        train_m = overall["train_metrics"]
        gap = overall["oof_vs_train_gap"]
        # A deep tree memorizes train -> train MAE very low, OOF MAE high
        self.assertLess(train_m["mae_bps"], overall["mae_bps"])
        self.assertGreater(gap["mae_bps"], 1.0)  # clear overfitting

    def test_clean_linear_model_shows_small_gap(self):
        rng = np.random.default_rng(3)
        n = 240
        x = rng.normal(size=(n, 4))
        w = np.array([1.5, -2.0, 0.5, 1.0])
        y = x @ w + rng.normal(size=n) * 0.01  # almost noise-free linear
        out = train_oof_and_metrics(
            x=x, y=y,
            sample_weight=np.ones(n),
            est_cost=np.zeros(n),
            folds=_two_folds(n),
            model_factory=lambda **_: LinearRegression(),
            decision_buffer_bps=1.0,
        )
        gap = out[3]["oof_vs_train_gap"]
        # A linear model generalizes -> the gap is negligible
        self.assertLess(abs(gap["mae_bps"]), 0.1)


if __name__ == "__main__":
    unittest.main()
