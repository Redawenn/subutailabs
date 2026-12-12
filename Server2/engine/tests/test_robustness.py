import math
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy.stats import norm

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from analytics.robustness import (  # noqa: E402
    compute_robustness_metrics,
    deflated_sharpe_ratio,
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
)


class PsrTests(unittest.TestCase):
    def test_normal_returns_match_closed_form(self):
        # skew=0, kurt=3 (normal) => denominator = 1 + 0.5*SR^2 (the kurtosis term exists for the normal case too)
        sr, n = 0.1, 101
        denom = 1.0 + 0.5 * sr * sr
        expected = float(norm.cdf(sr * math.sqrt(n - 1) / math.sqrt(denom)))
        psr = probabilistic_sharpe_ratio(sr, n, skew=0.0, kurtosis_pearson=3.0)
        self.assertAlmostEqual(psr, expected, places=10)

    def test_psr_monotonic_in_sharpe(self):
        a = probabilistic_sharpe_ratio(0.05, 100, 0.0, 3.0)
        b = probabilistic_sharpe_ratio(0.20, 100, 0.0, 3.0)
        self.assertLess(a, b)

    def test_psr_increases_with_sample_size(self):
        small = probabilistic_sharpe_ratio(0.1, 30, 0.0, 3.0)
        large = probabilistic_sharpe_ratio(0.1, 500, 0.0, 3.0)
        self.assertLess(small, large)


class DeflatedSharpeTests(unittest.TestCase):
    def test_single_trial_equals_psr(self):
        # num_trials < 2 => no deflation => DSR == PSR(vs 0)
        psr = probabilistic_sharpe_ratio(0.15, 200, 0.0, 3.0)
        dsr = deflated_sharpe_ratio(0.15, 200, 0.0, 3.0, num_trials=1)
        self.assertAlmostEqual(psr, dsr, places=12)

    def test_more_trials_lower_dsr(self):
        dsr_few = deflated_sharpe_ratio(0.15, 200, 0.0, 3.0, num_trials=5)
        dsr_many = deflated_sharpe_ratio(0.15, 200, 0.0, 3.0, num_trials=200)
        self.assertGreater(dsr_few, dsr_many)  # more trials => more deflation

    def test_expected_max_sharpe_grows_with_trials(self):
        v = 0.01
        self.assertEqual(expected_max_sharpe(v, 1), 0.0)
        self.assertGreater(expected_max_sharpe(v, 100), expected_max_sharpe(v, 5))


class ComputeRobustnessTests(unittest.TestCase):
    def test_positive_drift_high_psr(self):
        rng = np.random.default_rng(0)
        returns = rng.normal(loc=0.5, scale=1.0, size=300)  # clear positive drift
        out = compute_robustness_metrics(returns, num_trials=1)
        self.assertGreater(out["psr"], 0.99)
        self.assertAlmostEqual(out["psr"], out["deflated_sharpe"], places=12)

    def test_zero_mean_noise_much_weaker_than_drift(self):
        rng = np.random.default_rng(1)
        noise = compute_robustness_metrics(rng.normal(0.0, 1.0, size=400), num_trials=1)
        drift = compute_robustness_metrics(rng.normal(0.5, 1.0, size=400), num_trials=1)
        # Zero drift must give a clearly lower PSR than a strong positive drift and must not be certain
        self.assertLess(noise["psr"], drift["psr"])
        self.assertLess(noise["psr"], 0.99)

    def test_insufficient_data_returns_empty(self):
        self.assertEqual(compute_robustness_metrics([0.1, 0.2], num_trials=1), {})


if __name__ == "__main__":
    unittest.main()
