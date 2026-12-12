"""Statistical robustness metrics (Lopez de Prado).

- Probabilistic Sharpe Ratio (PSR): the probability that the observed Sharpe is truly
  above a threshold Sharpe (default 0), given a finite sample and non-normal returns
  (skew/kurtosis).
- Deflated Sharpe Ratio (DSR): deflates the multiple-testing (Optuna trial) bias;
  computes PSR using the expected maximum Sharpe as the threshold.

All functions are pure (no side effects). Uses scipy for the normal CDF/PPF.
"""

import math
from typing import Any, Dict, Optional, Sequence

import numpy as np
from scipy.stats import kurtosis as _kurtosis
from scipy.stats import norm
from scipy.stats import skew as _skew

EULER_GAMMA = 0.5772156649015329


def probabilistic_sharpe_ratio(
    sharpe: float,
    n_returns: int,
    skew: float,
    kurtosis_pearson: float,
    sharpe_benchmark: float = 0.0,
) -> Optional[float]:
    """PSR(sharpe > sharpe_benchmark). kurtosis_pearson: = 3 for a normal distribution."""
    if n_returns is None or n_returns < 2:
        return None
    denom = 1.0 - float(skew) * sharpe + ((float(kurtosis_pearson) - 1.0) / 4.0) * sharpe * sharpe
    if denom <= 0.0:
        return None
    z = (sharpe - float(sharpe_benchmark)) * math.sqrt(n_returns - 1.0) / math.sqrt(denom)
    return float(norm.cdf(z))


def expected_max_sharpe(variance_sharpe: Optional[float], num_trials: int) -> float:
    """Expected maximum Sharpe across multiple trials (deflation threshold).

    variance_sharpe: Sharpe variance across trials (if missing, the variance of the
    Sharpe estimator itself is used). No deflation if num_trials < 2 (returns 0).
    """
    if num_trials is None or int(num_trials) < 2 or not variance_sharpe or variance_sharpe <= 0.0:
        return 0.0
    n = float(int(num_trials))
    sd = math.sqrt(float(variance_sharpe))
    term = (1.0 - EULER_GAMMA) * float(norm.ppf(1.0 - 1.0 / n)) + EULER_GAMMA * float(
        norm.ppf(1.0 - 1.0 / (n * math.e))
    )
    return float(sd * term)


def deflated_sharpe_ratio(
    sharpe: float,
    n_returns: int,
    skew: float,
    kurtosis_pearson: float,
    num_trials: int,
    variance_sharpe: Optional[float] = None,
) -> Optional[float]:
    """DSR: PSR after multiple-testing deflation."""
    if n_returns is None or n_returns < 2:
        return None
    if variance_sharpe is None:
        denom = 1.0 - float(skew) * sharpe + ((float(kurtosis_pearson) - 1.0) / 4.0) * sharpe * sharpe
        variance_sharpe = (denom / (n_returns - 1.0)) if denom > 0.0 else None
    sr0 = expected_max_sharpe(variance_sharpe, num_trials)
    return probabilistic_sharpe_ratio(sharpe, n_returns, skew, kurtosis_pearson, sharpe_benchmark=sr0)


def compute_robustness_metrics(returns: Sequence[float], num_trials: int = 1) -> Dict[str, Any]:
    """PSR + Deflated Sharpe from a per-period (daily) return series.

    Returns: {"sharpe_periodic", "n_returns", "psr", "deflated_sharpe", "num_trials"}
    Returns {} if there is not enough data.
    """
    arr = np.asarray([float(v) for v in returns if v is not None], dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n = int(arr.size)
    if n < 3:
        return {}
    mean = float(arr.mean())
    sd = float(arr.std(ddof=1))
    if sd <= 0.0:
        return {}
    sharpe = mean / sd
    skew = float(_skew(arr, bias=False))
    kurt_pearson = float(_kurtosis(arr, fisher=False, bias=False))  # normal = 3
    psr = probabilistic_sharpe_ratio(sharpe, n, skew, kurt_pearson, 0.0)
    dsr = deflated_sharpe_ratio(sharpe, n, skew, kurt_pearson, int(num_trials))
    out: Dict[str, Any] = {
        "sharpe_periodic": sharpe,
        "n_returns": n,
        "num_trials": int(num_trials),
    }
    if psr is not None:
        out["psr"] = psr
    if dsr is not None:
        out["deflated_sharpe"] = dsr
    return out
