"""Produces the FULL performance summary + artifacts when a live session ends.

The counterpart of the backtest's `_build_results_payload` + `_write_v2_result_files`, but
live-specific: backtest-specific explainability such as model/SHAP/feature_importance is NOT
included; only **performance metrics** (trade statistics + wallet + equity risk/return).

Two layers:
- `build_live_summary(...)`: PURE merge (perf_metrics + wallet + equity_metrics).
  No disk/IO -> unit-testable offline. The output schema uses the same field names as
  backtest_summary (so the frontend can use the same components).
- `finalize_live_results(...)`: orchestration. Computes the equity analysis from the broker
  session_dir (compute_equity_analysis), builds the summary, writes json under results/ and
  returns the headline scalars + paths to be written to the DB.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_ENGINE_ROOT))


def _f(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
        if out != out:  # NaN
            return default
        return out
    except (TypeError, ValueError):
        return default


def _of(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        out = float(value)
        if out != out:
            return None
        return out
    except (TypeError, ValueError):
        return None


def _i(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def build_live_summary(
    *,
    performance_metrics: Dict[str, Any],
    wallet_summary: Dict[str, Any],
    equity_metrics: Optional[Dict[str, Any]] = None,
    symbol: str,
    timeframe: str,
    started_at_ms: Optional[int] = None,
    stopped_at_ms: Optional[int] = None,
    duration_seconds: int = 0,
    stop_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Builds the live performance summary (same fields as the backtest_summary schema).

    sharpe/sortino/calmar and the advanced risk metrics are taken from equity_metrics when
    available (computed from the compounding wallet equity); otherwise they fall back to the
    trade-based perf_metrics. All quote PnL/drawdown comes from the wallet authority.
    """
    perf = dict(performance_metrics or {})
    wal = dict(wallet_summary or {})
    em = dict(equity_metrics or {})

    def pick_optional(key: str) -> Optional[float]:
        # Equity first (if available), then perf.
        if key in em and em.get(key) is not None:
            return _of(em.get(key))
        return _of(perf.get(key))

    summary: Dict[str, Any] = {
        "mode": "live",
        "symbol": str(symbol or ""),
        "timeframe": str(timeframe or ""),
        "stop_reason": str(stop_reason) if stop_reason else None,
        "duration_seconds": int(max(0, int(duration_seconds))),
        "started_at_ms": int(started_at_ms) if started_at_ms is not None else None,
        "stopped_at_ms": int(stopped_at_ms) if stopped_at_ms is not None else None,
        # --- Trade statistics ---
        "trade_count": _i(perf.get("total_trades"), 0),
        "win_trades": _i(perf.get("win_trades"), 0),
        "loss_trades": _i(perf.get("loss_trades"), 0),
        "flat_trades": _i(perf.get("flat_trades"), 0),
        "long_trades": _i(perf.get("long_trades"), 0),
        "short_trades": _i(perf.get("short_trades"), 0),
        "long_ratio": _f(perf.get("long_ratio"), 0.0),
        "short_ratio": _f(perf.get("short_ratio"), 0.0),
        "flip_count": _i(perf.get("flip_count"), 0),
        "win_rate_pct": _f(perf.get("win_rate_pct"), 0.0),
        # --- Return / bps ---
        "avg_gross_bps": _f(perf.get("avg_gross_bps"), 0.0),
        "avg_net_bps": _f(perf.get("avg_net_bps"), 0.0),
        "expectancy_bps": _f(perf.get("expectancy_bps"), 0.0),
        "avg_win_bps": _f(perf.get("avg_win_bps"), 0.0),
        "avg_loss_bps": _f(perf.get("avg_loss_bps"), 0.0),
        "cumulative_net_bps": _f(perf.get("cumulative_net_bps"), 0.0),
        "best_trade_bps": _of(perf.get("best_trade_bps")),
        "worst_trade_bps": _of(perf.get("worst_trade_bps")),
        "profit_factor": _of(perf.get("profit_factor")),
        "payoff_ratio": _of(perf.get("payoff_ratio")),
        # --- Risk-adjusted (equity first) ---
        "sharpe": pick_optional("sharpe"),
        "sortino": pick_optional("sortino"),
        "calmar": pick_optional("calmar"),
        "max_drawdown_bps": _f(perf.get("max_drawdown_bps"), 0.0),
        "max_drawdown_quote": _f(perf.get("max_drawdown_quote"), 0.0),
        "max_consecutive_wins": _i(perf.get("max_consecutive_wins"), 0),
        "max_consecutive_losses": _i(perf.get("max_consecutive_losses"), 0),
        "exposure_pct": _of(perf.get("exposure_pct")),
        "avg_hold_minutes": _f(perf.get("avg_hold_minutes"), 0.0),
        # --- Quote PnL (wallet authority) ---
        "gross_pnl_quote": _f(perf.get("gross_pnl_quote"), 0.0),
        "net_pnl_quote": _f(perf.get("net_pnl_quote"), 0.0),
        # --- Advanced equity metrics (if available) ---
        "ann_return_pct": _of(em.get("ann_return_pct")),
        "ann_volatility_pct": _of(em.get("ann_volatility_pct")),
        "cagr_pct": _of(em.get("cagr_pct")),
        "var_95_bps": _of(em.get("var_95_bps")),
        "cvar_95_bps": _of(em.get("cvar_95_bps")),
        "max_drawdown_duration_days": _of(em.get("max_drawdown_duration_days")),
        "time_underwater_pct": _of(em.get("time_underwater_pct")),
    }

    wallet = {
        "initial_balance": _f(wal.get("initial_balance"), 0.0),
        "final_equity": _f(wal.get("final_equity"), 0.0),
        "final_cash": _f(wal.get("final_cash"), 0.0),
        "peak_equity": _f(wal.get("peak_equity"), 0.0),
        "total_return_pct": _f(wal.get("total_return_pct"), 0.0),
        "return_on_initial_pct": _f(wal.get("return_on_initial_pct"), 0.0),
        "realized_pnl_quote": _f(wal.get("realized_pnl_quote"), 0.0),
        "gross_pnl_quote": _f(wal.get("gross_pnl_quote"), 0.0),
        "total_fees_quote": _f(wal.get("total_fees_quote"), 0.0),
        "max_drawdown_quote": _f(wal.get("max_drawdown_quote"), 0.0),
        "max_drawdown_pct": _f(wal.get("max_drawdown_pct"), 0.0),
        "ruin": bool(wal.get("ruin", False)),
    }
    summary["wallet"] = wallet
    # Two frequently used fields are also at the top level for the frontend's convenience:
    summary["final_equity"] = wallet["final_equity"]
    summary["total_return_pct"] = wallet["total_return_pct"]
    return summary


def headline_metrics(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Extracts the headline for the scalar columns of the live_session_results table."""
    return {
        "trade_count": _i(summary.get("trade_count"), 0),
        "win_rate_pct": _of(summary.get("win_rate_pct")),
        "avg_net_bps": _of(summary.get("avg_net_bps")),
        "cumulative_net_bps": _of(summary.get("cumulative_net_bps")),
        "net_pnl_quote": _of(summary.get("net_pnl_quote")),
        "gross_pnl_quote": _of(summary.get("gross_pnl_quote")),
        "sharpe": _of(summary.get("sharpe")),
        "sortino": _of(summary.get("sortino")),
        "calmar": _of(summary.get("calmar")),
        "profit_factor": _of(summary.get("profit_factor")),
        "max_drawdown_bps": _of(summary.get("max_drawdown_bps")),
        "max_drawdown_quote": _of(summary.get("max_drawdown_quote")),
        "final_equity": _of(summary.get("final_equity")),
        "total_return_pct": _of(summary.get("total_return_pct")),
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, default=str, indent=2)


def finalize_live_results(
    *,
    session_dir: str,
    results_dir: str,
    stats: Dict[str, Any],
    symbol: str,
    timeframe: str,
    started_at_ms: Optional[int],
    stopped_at_ms: Optional[int],
    duration_seconds: int,
    stop_reason: Optional[str],
    artifact_root_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Computes the equity analysis from the broker session_dir, writes the live_summary + equity_curve
    json files under results_dir and returns the payload to be written to the DB.

    `stats`: PaperBrokerRunner.get_stats() (contains performance_metrics + wallet_summary).
    Returns: {"summary", "equity_curve", "headline", "paths"}.
    """
    try:
        from analytics.equity_analysis import compute_equity_analysis
    except ModuleNotFoundError:  # pragma: no cover
        from engine.analytics.equity_analysis import compute_equity_analysis

    perf = dict(stats.get("performance_metrics") or {})
    wal = dict(stats.get("wallet_summary") or {})

    equity_points: List[Dict[str, Any]] = []
    equity_metrics: Dict[str, Any] = {}
    try:
        analysis = compute_equity_analysis(str(session_dir or ""), num_trials=1)
        equity_points = list(analysis.get("points") or [])
        equity_metrics = dict(analysis.get("metrics") or {})
    except Exception:
        equity_points = []
        equity_metrics = {}

    summary = build_live_summary(
        performance_metrics=perf,
        wallet_summary=wal,
        equity_metrics=equity_metrics,
        symbol=symbol,
        timeframe=timeframe,
        started_at_ms=started_at_ms,
        stopped_at_ms=stopped_at_ms,
        duration_seconds=duration_seconds,
        stop_reason=stop_reason,
    )
    equity_curve = {"version": "v2", "points": equity_points}

    results_path = Path(str(results_dir))
    live_summary_path = results_path / "live_summary.json"
    equity_curve_path = results_path / "equity_curve.json"
    try:
        _write_json(live_summary_path, summary)
        _write_json(equity_curve_path, equity_curve)
    except Exception:
        pass

    session_path = Path(str(session_dir))
    paths = {
        "artifact_root_path": str(artifact_root_path) if artifact_root_path else None,
        "paperbroker_dir": str(session_path),
        "results_dir": str(results_path),
        "live_summary_path": str(live_summary_path),
        "equity_curve_path": str(equity_curve_path),
        "trades_path": str(session_path / "trades_closed.parquet"),
        "wallet_timeline_path": str(session_path / "wallet_timeline.parquet"),
    }
    return {
        "summary": summary,
        "equity_curve": equity_curve,
        "headline": headline_metrics(summary),
        "paths": paths,
    }
