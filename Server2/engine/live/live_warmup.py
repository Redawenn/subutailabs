"""Warm-up: build the lookback window from durable sources when a live session starts.

Principle (plan A.6): the warm-up state does NOT rely on RAM; it is rebuilt on every
start/resume. Two rings are seeded:

- Bar ring (feature lookback): the last (max_lookback + buffer) bars from normalized parquet,
  reusing the `_load_*_range` loaders. Loader output = the backtest base sub-frame -> the
  base_frame built from the ring is identical to _load_base_range (parity).
- Quote ring (broker 1m OHLCV): the last N 1m bars from REST `/fapi/v1/klines` or parquet.

Keeping parquet up to date until "now" is an operational requirement (precompute must run
regularly); when a gap remains, it is filled from REST (price-based).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

import numpy as np
import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from live.live_aggregator import build_klines_1m_bar
except ModuleNotFoundError:  # pragma: no cover
    from engine.live.live_aggregator import build_klines_1m_bar


# Price-based aggtrade fields that REST /fapi/v1/klines (OHLCV) can fully provide.
# Any other field (vwap, taker_imbalance, qty_std, metrics_*, mark_price...) cannot be built
# from REST -> that model is considered "rich" and needs parquet.
PRICE_BACKFILLABLE_FIELDS = {
    "price_open",
    "price_high",
    "price_low",
    "price_close",
    "price_volume",
}


def is_price_only_warmable(required_groups: Iterable[str], required_fields: Iterable[str]) -> bool:
    """Does the model only use price-based features (that can be filled from REST klines)?

    Condition: the source group is ONLY aggtrade AND all required_fields are price fields (OHLCV).
    If metrics/markprice are needed or a rich aggtrade field (vwap, taker_imbalance...) is used,
    returns False -> parquet/warm-up is needed.
    """
    groups = {str(g).strip().lower() for g in (required_groups or set()) if str(g).strip()}
    fields = {str(f).strip().lower() for f in (required_fields or set()) if str(f).strip()}
    if not groups or not groups.issubset({"aggtrade"}):
        return False
    if not fields:
        return False
    return fields.issubset(PRICE_BACKFILLABLE_FIELDS)


async def warmup_bar_ring_from_rest_klines(
    *,
    feed: Any,
    ring: Any,
    symbol: str,
    timeframe: str,
    timeframe_ms: int,
    end_ms: int,
    max_lookback: int,
    buffer_bars: int = 8,
) -> int:
    """Fills the bar ring from REST klines (model tf) for price-based models.

    NO parquet needed: indicators such as RSI/MACD/Bollinger only need OHLCV; REST
    `/fapi/v1/klines` returns up to 1500 bars instantly -> the ~70 min wait disappears.
    The produced aggtrade bar only carries the price columns (the others are not selected in a
    price-only model, so _assemble_base_frame does not need them). Only CLOSED bars are loaded.
    Returns: the number of bars added to the ring.
    """
    limit = min(max(int(max_lookback) + int(buffer_bars), 1), 1500)
    klines = await feed.fetch_klines(
        symbol=symbol, interval=str(timeframe), limit=limit, end_time_ms=int(end_ms)
    )
    frame = rest_klines_to_quote_frame(klines, symbol=symbol)  # [timestamp, symbol, price_*]
    if frame.empty:
        return 0
    # Excludes the bar that is still forming (not closed): open_time < the current tf bar open.
    cutoff = (int(end_ms) // int(timeframe_ms)) * int(timeframe_ms)
    frame = frame[frame["timestamp"] < cutoff]
    appended = 0
    for i in range(len(frame)):
        row = frame.iloc[[i]]
        ts = int(pd.to_numeric(row["timestamp"], errors="coerce").iloc[0])
        if ts % int(timeframe_ms) != 0:
            continue
        ring.append_bar(timestamp=ts, group_rows={"aggtrade": row})
        appended += 1
    return appended


def warmup_bar_ring(
    *,
    runner: Any,
    ring: Any,
    symbol: str,
    timeframe_ms: int,
    end_ms: int,
    max_lookback: int,
    required_groups: Iterable[str],
    buffer_bars: int = 8,
) -> int:
    """Seeds the bar ring with the last (max_lookback + buffer) bars from normalized parquet.

    `runner`: a FeaturePlanPipelineRunner with resolved dirs (uses _load_*_range).
    Returns: the number of bars added to the ring.
    """
    symbol = str(symbol).upper().strip()
    groups: Set[str] = {str(g).strip().lower() for g in required_groups if str(g).strip()}
    lookback = max(1, int(max_lookback) + int(buffer_bars))
    start_ms = int(end_ms) - lookback * int(timeframe_ms)

    sub: Dict[str, pd.DataFrame] = {}
    if "aggtrade" in groups:
        sub["aggtrade"] = runner._load_aggtrade_range(
            symbol=symbol, start_time_ms=start_ms, end_time_ms=int(end_ms), strict_required=True
        )
    if "metrics" in groups:
        sub["metrics"] = runner._load_metrics_range(
            symbol=symbol, start_time_ms=start_ms, end_time_ms=int(end_ms), strict_required=True
        )
    if "markprice" in groups:
        sub["markprice"] = runner._load_markprice_range(
            symbol=symbol, start_time_ms=start_ms, end_time_ms=int(end_ms), strict_required=True
        )

    # Union (sorted) of the bar timestamps across all sub-frames -> seed for every bar.
    ts_set: Set[int] = set()
    for frame in sub.values():
        if frame is not None and not frame.empty:
            ts_set.update(int(t) for t in pd.to_numeric(frame["timestamp"], errors="coerce").dropna().astype(np.int64))
    appended = 0
    for ts in sorted(ts_set):
        group_rows: Dict[str, pd.DataFrame] = {}
        for group, frame in sub.items():
            if frame is None or frame.empty:
                continue
            r = frame.loc[frame["timestamp"] == ts]
            if not r.empty:
                group_rows[group] = r
        if group_rows:
            ring.append_bar(timestamp=ts, group_rows=group_rows)
            appended += 1
    return appended


def rest_klines_to_quote_frame(klines: Sequence[Sequence[Any]], *, symbol: str) -> pd.DataFrame:
    """Converts a Binance REST /fapi/v1/klines response (array of arrays) into a 1m OHLCV frame.

    Each kline: [open_time, open, high, low, close, volume, close_time, ...].
    Reuses build_klines_1m_bar -> the schema the broker expects (timestamp, symbol, price_*).
    """
    rows: List[pd.DataFrame] = []
    for k in klines or []:
        if not isinstance(k, (list, tuple)) or len(k) < 6:
            continue
        bar = build_klines_1m_bar(
            kline={"t": k[0], "o": k[1], "h": k[2], "l": k[3], "c": k[4], "v": k[5]},
            symbol=symbol,
        )
        rows.append(bar)
    if not rows:
        return pd.DataFrame(
            columns=["timestamp", "symbol", "price_open", "price_high", "price_low", "price_close", "price_volume"]
        )
    out = pd.concat(rows, axis=0, ignore_index=True)
    out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce").astype(np.int64)
    return out.sort_values("timestamp", kind="mergesort").drop_duplicates(
        subset=["timestamp"], keep="last"
    ).reset_index(drop=True)


def warmup_quote_ring_from_frame(*, quote_ring: Any, quote_frame: pd.DataFrame) -> int:
    """Loads the given 1m OHLCV frame into the quote ring (FIFO) in order."""
    if quote_frame is None or quote_frame.empty:
        return 0
    ordered = quote_frame.sort_values("timestamp", kind="mergesort").reset_index(drop=True)
    for i in range(len(ordered)):
        quote_ring.append_1m(ordered.iloc[[i]])
    return len(ordered)


async def warmup_quote_ring_from_rest(
    *,
    feed: Any,
    quote_ring: Any,
    symbol: str,
    limit: int = 500,
    end_ms: Optional[int] = None,
) -> int:
    """Seeds the quote ring from REST /fapi/v1/klines (1m) (network I/O)."""
    klines = await feed.fetch_klines(symbol=symbol, interval="1m", limit=int(limit), end_time_ms=end_ms)
    frame = rest_klines_to_quote_frame(klines, symbol=symbol)
    return warmup_quote_ring_from_frame(quote_ring=quote_ring, quote_frame=frame)
