"""Paper wallet: isolated balance/equity accounting per run (pure, no side effects).

Sizing model `equity_fraction`:
    notional = equity_fraction * equity * leverage
    qty      = notional / entry_price

Compounding is a natural result: since the notional is scaled from the current equity on
every open, equity_{t+1} = equity_t * (1 + equity_fraction * leverage * net_bps_t / 10000).
So the per-trade bps return (the raw return of the signal) does NOT change; the wallet only
applies the fraction*leverage scale and produces the real (compounded) equity.

Leverage only scales the notional; maintenance margin / liquidation is NOT MODELED.
The only safeguard is a ruin guard -> after a close, no new position can be opened if equity <= 0.
Costs are a fixed fee (bps), converted to quote with `(cost_bps/10000) * entry_notional`.
A single symbol / one position per symbol is assumed (the broker guarantees this), so
equity == cash when a position is opened.
"""

import math
from typing import Any, Dict, List, Optional


EPS = 1e-12


class Wallet:
    def __init__(
        self,
        *,
        initial_balance: float,
        equity_fraction: float,
        leverage: float = 1.0,
        min_notional_quote: float = 0.0,
    ):
        initial_balance = float(initial_balance)
        equity_fraction = float(equity_fraction)
        leverage = float(leverage)
        if not math.isfinite(initial_balance) or initial_balance <= 0.0:
            raise ValueError("initial_balance must be positive and finite")
        if not math.isfinite(equity_fraction) or equity_fraction <= 0.0 or equity_fraction > 1.0:
            raise ValueError("equity_fraction must be in the range (0, 1]")
        if not math.isfinite(leverage) or leverage < 1.0:
            raise ValueError("leverage must be >= 1")

        self.initial_balance = initial_balance
        self.equity_fraction = equity_fraction
        self.leverage = leverage
        self.min_notional_quote = max(0.0, float(min_notional_quote))

        # Runtime accounting state.
        self.cash = initial_balance
        self.equity = initial_balance
        self.peak_equity = initial_balance
        self.total_fees_quote = 0.0
        self.gross_pnl_quote = 0.0
        self.realized_pnl_quote = 0.0
        self.max_drawdown_quote = 0.0
        self.max_drawdown_pct = 0.0
        self.ruin = False
        self.ruin_ts: Optional[int] = None

        # Exposure (notional/equity) statistics.
        self.exposure_sum = 0.0
        self.exposure_count = 0
        self.max_exposure_pct = 0.0

        # Snapshot time series of closes (and the start).
        self.timeline: List[Dict[str, Any]] = []

    def start(self, ts_ms: int) -> None:
        """Writes the starting equity point (initial_balance) to the time series."""
        self.timeline.append(self._snapshot(int(ts_ms), exposure_pct=0.0, realized_pnl_quote=0.0))

    def can_open(self) -> bool:
        """A new position can be opened if there is no ruin and equity is positive."""
        return (not self.ruin) and self.equity > EPS

    def notional_for_entry(self) -> float:
        """Notional of the position to open = equity_fraction * equity * leverage.

        At open time (flat) equity == cash. Returns 0 below min_notional or when a position
        cannot be opened (the broker guards this)."""
        if not self.can_open():
            return 0.0
        notional = self.equity_fraction * self.equity * self.leverage
        if (not math.isfinite(notional)) or notional <= 0.0:
            return 0.0
        if notional < self.min_notional_quote:
            return 0.0
        return float(notional)

    def record_close(
        self,
        *,
        gross_return_bps: float,
        realized_cost_bps: float,
        entry_notional: float,
        ts_ms: int,
    ) -> Dict[str, Any]:
        """Books a position close; updates cash/equity/drawdown.

        The per-trade bps return (gross/net) does NOT change; quote PnL = (bps/10000) * entry_notional.
        Returns: the wallet fields to add to the trade payload."""
        gross_return_bps = float(gross_return_bps)
        realized_cost_bps = float(realized_cost_bps)
        entry_notional = float(entry_notional)
        if (not math.isfinite(entry_notional)) or entry_notional < 0.0:
            entry_notional = 0.0

        equity_before = float(self.equity)
        gross_pnl_quote = (gross_return_bps / 10_000.0) * entry_notional
        cost_quote = (realized_cost_bps / 10_000.0) * entry_notional
        net_pnl_quote = gross_pnl_quote - cost_quote

        self.cash += net_pnl_quote
        self.equity = self.cash  # flat after the close -> equity == cash
        self.gross_pnl_quote += gross_pnl_quote
        self.realized_pnl_quote += net_pnl_quote
        self.total_fees_quote += cost_quote

        if self.equity > self.peak_equity:
            self.peak_equity = self.equity
        dd_quote = self.peak_equity - self.equity
        if dd_quote > self.max_drawdown_quote:
            self.max_drawdown_quote = dd_quote
        dd_pct = (dd_quote / self.peak_equity * 100.0) if self.peak_equity > EPS else 0.0
        if dd_pct > self.max_drawdown_pct:
            self.max_drawdown_pct = dd_pct

        exposure_pct = (entry_notional / equity_before * 100.0) if equity_before > EPS else 0.0
        self.exposure_sum += exposure_pct
        self.exposure_count += 1
        if exposure_pct > self.max_exposure_pct:
            self.max_exposure_pct = exposure_pct

        return_on_equity_pct = (net_pnl_quote / equity_before * 100.0) if equity_before > EPS else 0.0

        if self.equity <= EPS and not self.ruin:
            self.ruin = True
            self.ruin_ts = int(ts_ms)

        self.timeline.append(
            self._snapshot(int(ts_ms), exposure_pct=exposure_pct, realized_pnl_quote=net_pnl_quote)
        )

        return {
            "entry_notional_quote": float(entry_notional),
            "gross_pnl_quote": float(gross_pnl_quote),
            "fees_quote": float(cost_quote),
            "realized_pnl_quote": float(net_pnl_quote),
            "equity_before": float(equity_before),
            "equity_after": float(self.equity),
            "return_on_equity_pct": float(return_on_equity_pct),
            "exposure_pct": float(exposure_pct),
            "leverage": float(self.leverage),
        }

    def _snapshot(self, ts_ms: int, *, exposure_pct: float, realized_pnl_quote: float) -> Dict[str, Any]:
        drawdown_pct = (
            (self.equity / self.peak_equity - 1.0) * 100.0 if self.peak_equity > EPS else 0.0
        )
        return {
            "timestamp": int(ts_ms),
            "cash": float(self.cash),
            "equity": float(self.equity),
            "peak_equity": float(self.peak_equity),
            "drawdown_pct": float(drawdown_pct),
            "exposure_pct": float(exposure_pct),
            "realized_pnl_quote": float(realized_pnl_quote),
        }

    def summary(self) -> Dict[str, Any]:
        total_return_pct = (self.equity / self.initial_balance - 1.0) * 100.0
        avg_exposure_pct = (self.exposure_sum / self.exposure_count) if self.exposure_count > 0 else 0.0
        return {
            "initial_balance": float(self.initial_balance),
            "final_equity": float(self.equity),
            "final_cash": float(self.cash),
            "peak_equity": float(self.peak_equity),
            "total_return_pct": float(total_return_pct),
            "return_on_initial_pct": float(total_return_pct),
            "realized_pnl_quote": float(self.realized_pnl_quote),
            "gross_pnl_quote": float(self.gross_pnl_quote),
            "total_fees_quote": float(self.total_fees_quote),
            "max_drawdown_quote": float(self.max_drawdown_quote),
            "max_drawdown_pct": float(self.max_drawdown_pct),
            "configured_leverage": float(self.leverage),
            "equity_fraction": float(self.equity_fraction),
            "avg_exposure_pct": float(avg_exposure_pct),
            "max_exposure_pct": float(self.max_exposure_pct),
            "ruin": bool(self.ruin),
            "ruin_ts": int(self.ruin_ts) if self.ruin_ts is not None else None,
        }
