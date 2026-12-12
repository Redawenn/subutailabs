"""Equity curve + benchmark + annualized return/risk analysis.

Pure functions (no side effects, pandas/math only). From `trades_closed.parquet`
and `price_series.parquet` in the paperbroker session folder it computes:
  - the benchmark (Buy & Hold return of the traded symbol),
  - annualized Sharpe/Sortino/Calmar, CAGR, volatility,
  - VaR/CVaR, skew/kurtosis, drawdown duration / underwater.
If there is not enough data, the related keys are not produced (the UI shows '-').
"""

import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

try:
    from analytics.robustness import compute_robustness_metrics
except ModuleNotFoundError:  # pragma: no cover - alternative import path
    from engine.analytics.robustness import compute_robustness_metrics

# Crypto trades 24/7, so the number of days per year = 365.
ANNUALIZATION_DAYS = 365.0
RISK_EPS = 1e-12
# Short backtests give too few observations on a daily grid; below this threshold an hourly grid is used.
SHORT_BACKTEST_DAYS = 45.0
# CAGR (compounding extrapolation) is only meaningful for windows longer than this many days.
MIN_DAYS_FOR_CAGR = 14.0
# Minimum window/observations for annualized risk metrics to be considered "reliable".
MIN_RELIABLE_DAYS = 21.0
MIN_RELIABLE_OBS = 30


def _finite_or_none(value: Any) -> Optional[float]:
    try:
        raw = float(value)
    except Exception:
        return None
    return raw if math.isfinite(raw) else None


def load_price_series_frame(session_dir: str) -> Optional[pd.DataFrame]:
    """Loads price_series.parquet (timestamp, close) as a cleaned, sorted DataFrame."""
    if not session_dir:
        return None
    path = (Path(session_dir) / "price_series.parquet").resolve()
    if not path.exists() or not path.is_file():
        return None
    try:
        df = pd.read_parquet(path)
    except Exception:
        return None
    if "timestamp" not in df.columns or "close" not in df.columns:
        return None
    out = df[["timestamp", "close"]].copy()
    out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce")
    out["close"] = pd.to_numeric(out["close"], errors="coerce")
    out = out.dropna().sort_values("timestamp")
    return out if not out.empty else None


def load_wallet_equity_frame(session_dir: str) -> Optional[pd.DataFrame]:
    """Loads the wallet equity time series (ts, equity) as a sorted DataFrame.

    Uses `wallet_timeline.parquet` first (the broker's initial + per-close snapshots),
    otherwise the `equity_after` column of `trades_closed.parquet`. The first row is
    the starting balance (initial_balance baseline)."""
    if not session_dir:
        return None
    base = Path(session_dir)

    wt_path = (base / "wallet_timeline.parquet").resolve()
    if wt_path.exists() and wt_path.is_file():
        try:
            df = pd.read_parquet(wt_path)
        except Exception:
            df = None
        if df is not None and "timestamp" in df.columns and "equity" in df.columns:
            out = df[["timestamp", "equity"]].rename(columns={"timestamp": "ts"}).copy()
            out["ts"] = pd.to_numeric(out["ts"], errors="coerce")
            out["equity"] = pd.to_numeric(out["equity"], errors="coerce")
            out = out.dropna().sort_values("ts").reset_index(drop=True)
            if not out.empty:
                return out

    # Fallback: trades_closed.equity_after (+ the first trade's equity_before = baseline).
    tr_path = (base / "trades_closed.parquet").resolve()
    if tr_path.exists() and tr_path.is_file():
        try:
            trades = pd.read_parquet(tr_path)
        except Exception:
            return None
        if "exit_ts" in trades.columns and "equity_after" in trades.columns:
            tr = trades.copy()
            tr["exit_ts"] = pd.to_numeric(tr["exit_ts"], errors="coerce")
            tr["equity_after"] = pd.to_numeric(tr["equity_after"], errors="coerce")
            tr = tr.dropna(subset=["exit_ts", "equity_after"]).sort_values("exit_ts").reset_index(drop=True)
            if tr.empty:
                return None
            rows = []
            if "entry_ts" in tr.columns and "equity_before" in tr.columns:
                base_ts = pd.to_numeric(tr["entry_ts"], errors="coerce").iloc[0]
                base_eq = pd.to_numeric(tr["equity_before"], errors="coerce").iloc[0]
                if pd.notna(base_ts) and pd.notna(base_eq):
                    rows.append({"ts": float(base_ts), "equity": float(base_eq)})
            for _, row in tr.iterrows():
                rows.append({"ts": float(row["exit_ts"]), "equity": float(row["equity_after"])})
            out = pd.DataFrame(rows).sort_values("ts").reset_index(drop=True)
            return out if not out.empty else None

    return None


def _longest_underwater_run(underwater: "pd.Series") -> float:
    """Length (in bars) of the longest consecutive run of True values in the underwater bool series."""
    max_run = 0
    current = 0
    for flag in underwater.tolist():
        if bool(flag):
            current += 1
            if current > max_run:
                max_run = current
        else:
            current = 0
    return float(max_run)


def compute_equity_analysis(session_dir: str, num_trials: int = 1) -> Dict[str, Any]:
    """Computes equity points + risk/return metrics from the session folder.

    Returns: {"points": [ {timestamp, equity_pct, benchmark_pct, drawdown_pct}, ... ],
              "metrics": { scalar metrics to be merged into backtest_summary }}
    """
    empty: Dict[str, Any] = {"points": [], "metrics": {}}
    session_dir = str(session_dir or "").strip()
    if not session_dir:
        return empty

    # Strategy equity now comes from the WALLET (compounding, real balance). Falls back to
    # trades_closed.equity_after if wallet_timeline is missing. First row = starting balance (baseline).
    equity_frame = load_wallet_equity_frame(session_dir)
    if equity_frame is None or equity_frame.empty:
        return empty

    initial_balance = float(equity_frame["equity"].iloc[0])
    if (not math.isfinite(initial_balance)) or initial_balance <= 0.0:
        return empty

    frame = equity_frame.rename(columns={"ts": "exit_ts"}).copy()
    # Level = equity/initial (compounding). equity_pct = (level-1)*100 (percentage points).
    frame["equity_level"] = frame["equity"] / initial_balance
    frame["equity_pct"] = (frame["equity_level"] - 1.0) * 100.0
    # Drawdown from the level (geometric): (equity/peak - 1) * 100.
    frame["drawdown_pct"] = (frame["equity"] / frame["equity"].cummax() - 1.0) * 100.0

    metrics: Dict[str, Any] = {}
    total_return_pct = float(frame["equity_pct"].iloc[-1])
    max_dd_pct = float(-frame["drawdown_pct"].min()) if not frame["drawdown_pct"].empty else 0.0

    # --- Benchmark: Buy & Hold return of the traded symbol (from price_series) ---
    price = load_price_series_frame(session_dir)
    frame["benchmark_pct"] = 0.0
    if price is not None and len(price) >= 2:
        close_first = float(price["close"].iloc[0])
        close_last = float(price["close"].iloc[-1])
        if close_first > 0.0:
            metrics["benchmark_return_pct"] = (close_last / close_first - 1.0) * 100.0
            metrics["excess_return_pct"] = total_return_pct - metrics["benchmark_return_pct"]
            eq_keys = frame[["exit_ts"]].copy()
            eq_keys["exit_ts"] = eq_keys["exit_ts"].astype("int64")
            pr = price.copy()
            pr["timestamp"] = pr["timestamp"].astype("int64")
            merged = pd.merge_asof(
                eq_keys.sort_values("exit_ts"),
                pr.sort_values("timestamp"),
                left_on="exit_ts",
                right_on="timestamp",
                direction="backward",
            )
            bench = ((merged["close"].to_numpy() / close_first) - 1.0) * 100.0
            frame["benchmark_pct"] = pd.Series(bench, index=frame.index).fillna(0.0)

    # --- Return series: hourly grid for short backtests, daily for long ones (adaptive) ---
    # GEOMETRIC: pct_change over the equity LEVEL (equity/initial) -> compounding returns.
    ts_index = pd.to_datetime(frame["exit_ts"], unit="ms", utc=True, errors="coerce")
    eq_series = pd.Series(frame["equity_level"].to_numpy(), index=ts_index).dropna()
    eq_series = eq_series[~eq_series.index.duplicated(keep="last")].sort_index()

    if len(eq_series) >= 2:
        elapsed_days = max((eq_series.index[-1] - eq_series.index[0]).total_seconds() / 86400.0, 0.0)
        metrics["risk_window_days"] = float(elapsed_days)

        # CAGR only for long enough windows (compounding extrapolation is misleading on short windows).
        if elapsed_days >= MIN_DAYS_FOR_CAGR:
            growth = 1.0 + total_return_pct / 100.0
            if growth > 0.0:
                metrics["cagr_pct"] = (growth ** (ANNUALIZATION_DAYS / elapsed_days) - 1.0) * 100.0

        # Adaptive granularity: short backtest -> hourly (more observations), long -> daily.
        if elapsed_days < SHORT_BACKTEST_DAYS:
            freq, bars_per_year, bar_days = "h", ANNUALIZATION_DAYS * 24.0, 1.0 / 24.0
        else:
            freq, bars_per_year, bar_days = "D", ANNUALIZATION_DAYS, 1.0

        grid = pd.date_range(eq_series.index[0].floor(freq), eq_series.index[-1].ceil(freq), freq=freq)
        if len(grid) >= 3:
            grid_level = (
                eq_series.reindex(eq_series.index.union(grid))
                .sort_index()
                .ffill()
                .reindex(grid)
                .ffill()
                .fillna(1.0)  # starting level = 1.0 (initial balance)
            )
            ret = grid_level.pct_change().dropna()  # per-bar geometric return (ratio)
            n_ret = int(len(ret))
            if n_ret >= 2:
                mean_r = float(ret.mean())
                std_r = float(ret.std(ddof=1))
                ann_factor = math.sqrt(bars_per_year)
                metrics["ann_return_pct"] = mean_r * bars_per_year * 100.0
                if std_r > RISK_EPS:
                    metrics["ann_volatility_pct"] = std_r * ann_factor * 100.0
                    metrics["sharpe"] = (mean_r / std_r) * ann_factor
                downside = ret[ret < 0.0]
                if len(downside) >= 1:
                    downside_std = float((downside.pow(2).mean()) ** 0.5)
                    if downside_std > RISK_EPS:
                        metrics["sortino"] = (mean_r / downside_std) * ann_factor
                # VaR/CVaR 95% (from the bar return distribution, in bps; losses are positive)
                var_q = float(ret.quantile(0.05))
                metrics["var_95_bps"] = -var_q * 10_000.0
                tail = ret[ret <= var_q]
                if len(tail) >= 1:
                    metrics["cvar_95_bps"] = -float(tail.mean()) * 10_000.0
                if n_ret >= 3:
                    metrics["return_skew"] = _finite_or_none(ret.skew())
                    metrics["return_kurtosis"] = _finite_or_none(ret.kurt())
                    # PSR + Deflated Sharpe (multiple-testing deflation: num_trials)
                    metrics.update(compute_robustness_metrics(ret.tolist(), num_trials=num_trials))

            # Reliability of the annualized risk metrics (short backtest warning).
            metrics["risk_metrics_reliable"] = bool(
                elapsed_days >= MIN_RELIABLE_DAYS and n_ret >= MIN_RELIABLE_OBS
            )

            # Drawdown duration / underwater (on the grid; converted to days with bar_days).
            peak = grid_level.cummax()
            underwater = grid_level < (peak - RISK_EPS)
            metrics["time_underwater_pct"] = float(underwater.mean() * 100.0)
            metrics["max_drawdown_duration_days"] = float(_longest_underwater_run(underwater) * bar_days)
            dd_grid = grid_level - peak
            trough_pos = int(dd_grid.to_numpy().argmin())
            trough_peak = float(peak.iloc[trough_pos])
            after = grid_level.iloc[trough_pos:]
            recovered = after[after >= (trough_peak - RISK_EPS)]
            if len(recovered) > 0:
                metrics["recovery_days"] = float(
                    (recovered.index[0] - grid_level.index[trough_pos]).total_seconds() / 86400.0
                )
            else:
                metrics["recovery_days"] = None  # still underwater

    # Calmar: annual return / max drawdown (not computed otherwise)
    ann_ret = metrics.get("ann_return_pct")
    if ann_ret is not None and max_dd_pct > RISK_EPS:
        metrics["calmar"] = float(ann_ret) / max_dd_pct

    # --- Display points (downsampled to 240, including benchmark + drawdown) ---
    display = frame
    if len(frame) > 240:
        stride = max(1, int(math.ceil(len(frame) / 240)))
        display = pd.concat([frame.iloc[::stride], frame.tail(1)]).drop_duplicates(subset=["exit_ts"], keep="last")

    points: List[Dict[str, Any]] = []
    display_ts = pd.to_datetime(display["exit_ts"], unit="ms", utc=True, errors="coerce")
    for idx, row in display.reset_index(drop=True).iterrows():
        timestamp = display_ts.iloc[idx]
        if pd.isna(timestamp):
            continue
        points.append(
            {
                "timestamp": timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "equity_pct": float(row["equity_pct"]),
                "benchmark_pct": float(row["benchmark_pct"]),
                "drawdown_pct": float(row["drawdown_pct"]),
            }
        )
    return {"points": points, "metrics": metrics}
