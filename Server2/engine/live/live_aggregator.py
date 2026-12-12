"""Live bar aggregator -- single-bar bridge to the pure precompute functions.

Goal: convert the raw events collected from the live WS stream (aggTrade, kline_1m, markPrice)
into a normalized bar that is **exactly the same** as the one produced by the existing precompute
(tools/source_precompute) pure functions. NO new aggregation math is written; only a
"live window -> existing function -> single-row normalized frame" bridge is built.

This makes the live bar bit-identical to the normalized parquet that replay reads
(model inputs are not corrupted). Parity test: tests/live/test_live_aggregator_parity.py.

Status:
- aggtrade : COMPLETE (deterministic, highest algorithmic risk -> bit-parity test).
- 1m OHLCV : COMPLETE (from the kline_1m close event).
- markprice: finalized in Phase 2 (the per-tf close-sample schema is to be validated against _load_base_range).
- metrics  : finalized in Phase 2 (event_time string schema + metrics_* rename against _load_base_range).

Runs IN-PROCESS in the worker process. The `tools.*` import resolves when the repository root
is on sys.path; for safety the repository root is added to the path below.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

# Repository root on sys.path (for in-process tools.* / services.* imports).
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from tools.source_precompute.build_source_buckets import (  # noqa: E402
    AggtradeWork,
    _aggregate_prepared_aggtrade,
)
from tools.source_precompute.build_klines_dataset import (  # noqa: E402
    _normalize_kline_frame,
)


class LiveAggregatorError(ValueError):
    """Invalid live aggregation input."""


# `_aggregate_prepared_aggtrade` produces a fixed column order for a filled (with trades)
# bucket; for an empty bucket (the empty-attach path) the column order differs.
# Normalized parquet always carries the FILLED order because every day has >=1 trade. So that
# empty and filled bars carry the same schema in the live single-bar bridge, the output is ALWAYS
# brought into this canonical (filled) order. The order is derived from precompute with a single
# synthetic bar (not hardcoded -> it follows automatically if precompute changes).
# In addition: the empty-attach path does NOT cast `has_trade` to int8 (the filled path does),
# so some int dtypes of an empty bar drift from a filled bar. Since normalized parquet is always
# FILLED, the canonical dtypes are also taken from the probe (filled bar) and applied.
_CANONICAL_AGGTRADE_COLUMNS: Optional[list] = None
_CANONICAL_AGGTRADE_DTYPES: Optional[dict] = None


def _ensure_canonical_aggtrade_schema() -> None:
    global _CANONICAL_AGGTRADE_COLUMNS, _CANONICAL_AGGTRADE_DTYPES
    if _CANONICAL_AGGTRADE_COLUMNS is not None:
        return
    probe = AggtradeWork(
        ts=np.array([0], dtype=np.int64),
        price=np.array([1.0], dtype=np.float64),
        qty=np.array([1.0], dtype=np.float64),
        notional=np.array([1.0], dtype=np.float64),
        trade_count_raw=np.array([1.0], dtype=np.float64),
        buy_qty=np.array([1.0], dtype=np.float64),
        sell_qty=np.array([0.0], dtype=np.float64),
        buy_notional=np.array([1.0], dtype=np.float64),
    )
    frame = _aggregate_prepared_aggtrade(
        work=probe, symbol="PROBE", day_start_ms=0, timeframe_ms=300000
    )
    _CANONICAL_AGGTRADE_COLUMNS = list(frame.columns)
    _CANONICAL_AGGTRADE_DTYPES = {col: frame[col].dtype for col in frame.columns}


def _canonical_aggtrade_columns() -> list:
    _ensure_canonical_aggtrade_schema()
    return list(_CANONICAL_AGGTRADE_COLUMNS)


def _canonical_aggtrade_dtypes() -> dict:
    _ensure_canonical_aggtrade_schema()
    return dict(_CANONICAL_AGGTRADE_DTYPES)


# Binance @aggTrade combined-stream payload field names (default mapping).
# (In the combined stream they arrive under "data"; the caller must unwrap "data".)
_AGGTRADE_FIELDS = {
    "ts": "T",        # trade time (ms)
    "price": "p",     # price
    "qty": "q",       # quantity
    "maker": "m",     # is_buyer_maker
    "first_id": "f",  # first trade id
    "last_id": "l",   # last trade id
    "agg_id": "a",    # agg trade id
}


def _is_bar_aligned(bar_open_ms: int, timeframe_ms: int) -> bool:
    return int(timeframe_ms) > 0 and int(bar_open_ms) % int(timeframe_ms) == 0


def _aggtrade_work_from_events(
    events: Sequence[Mapping[str, Any]],
    *,
    bar_open_ms: int,
    timeframe_ms: int,
    field_map: Mapping[str, str],
) -> AggtradeWork:
    """Builds an AggtradeWork from live aggTrade events.

    Repeats EXACTLY the post-CSV numeric preparation of
    `tools...build_source_buckets._prepare_aggtrade_work` (mask, trade_count_raw, lexsort order,
    buy/sell split) -- the only difference is the input source (live events instead of a file).
    """
    bar_open_ms = int(bar_open_ms)
    timeframe_ms = int(timeframe_ms)
    window_end_ms = bar_open_ms + timeframe_ms

    n = len(events)
    if n == 0:
        return _empty_aggtrade_work()

    f_ts = field_map["ts"]
    f_price = field_map["price"]
    f_qty = field_map["qty"]
    f_maker = field_map["maker"]
    f_first = field_map.get("first_id")
    f_last = field_map.get("last_id")
    f_agg = field_map.get("agg_id")

    ts = np.empty(n, dtype=np.float64)
    price = np.empty(n, dtype=np.float64)
    qty = np.empty(n, dtype=np.float64)
    maker = np.zeros(n, dtype=bool)
    has_ids = f_first is not None and f_last is not None
    first_id = np.empty(n, dtype=np.float64) if has_ids else None
    last_id = np.empty(n, dtype=np.float64) if has_ids else None
    has_agg = f_agg is not None
    agg_id_f = np.empty(n, dtype=np.float64) if has_agg else None

    for i, ev in enumerate(events):
        ts[i] = _to_float(ev.get(f_ts))
        price[i] = _to_float(ev.get(f_price))
        qty[i] = _to_float(ev.get(f_qty))
        maker[i] = bool(ev.get(f_maker))
        if has_ids:
            first_id[i] = _to_float(ev.get(f_first))
            last_id[i] = _to_float(ev.get(f_last))
        if has_agg:
            agg_id_f[i] = _to_float(ev.get(f_agg))

    # trade_count_raw: same logic as _prepare_aggtrade_work.
    if has_ids:
        valid_ids = np.isfinite(first_id) & np.isfinite(last_id) & (last_id >= first_id)
        trade_count_raw = np.where(valid_ids, np.maximum(1.0, last_id - first_id + 1.0), 1.0)
    else:
        trade_count_raw = np.ones(n, dtype=np.float64)

    if has_agg:
        agg_id = np.where(np.isfinite(agg_id_f), agg_id_f, -1.0).astype(np.int64)
    else:
        agg_id = None

    # Mask: a BAR window instead of a day. The other conditions (finite/positive) are the same.
    mask = (
        np.isfinite(ts)
        & (ts > 0)
        & np.isfinite(price)
        & (price > 0)
        & np.isfinite(qty)
        & (qty > 0)
        & (ts >= bar_open_ms)
        & (ts < window_end_ms)
    )
    if not mask.any():
        return _empty_aggtrade_work()

    ts = ts[mask].astype(np.int64)
    price = price[mask]
    qty = qty[mask]
    maker = maker[mask]
    trade_count_raw = trade_count_raw[mask]
    if agg_id is not None:
        agg_id = agg_id[mask]

    # In-bucket ordering: stable by ts (+agg_id) -- same as precompute.
    if agg_id is not None:
        order = np.lexsort((agg_id, ts))
    else:
        order = np.argsort(ts, kind="stable")
    ts = ts[order]
    price = price[order]
    qty = qty[order]
    maker = maker[order]
    trade_count_raw = trade_count_raw[order]

    notional = price * qty
    buy_qty = np.where(maker, 0.0, qty)
    sell_qty = qty - buy_qty
    buy_notional = np.where(maker, 0.0, notional)

    return AggtradeWork(
        ts=ts,
        price=price,
        qty=qty,
        notional=notional,
        trade_count_raw=trade_count_raw,
        buy_qty=buy_qty,
        sell_qty=sell_qty,
        buy_notional=buy_notional,
    )


def _empty_aggtrade_work() -> AggtradeWork:
    z64 = np.empty(0, dtype=np.int64)
    zf = np.empty(0, dtype=np.float64)
    return AggtradeWork(
        ts=z64,
        price=zf.copy(),
        qty=zf.copy(),
        notional=zf.copy(),
        trade_count_raw=zf.copy(),
        buy_qty=zf.copy(),
        sell_qty=zf.copy(),
        buy_notional=zf.copy(),
    )


def build_aggtrade_bar(
    *,
    events: Sequence[Mapping[str, Any]],
    symbol: str,
    bar_open_ms: int,
    timeframe_ms: int,
    field_map: Optional[Mapping[str, str]] = None,
) -> pd.DataFrame:
    """Normalized aggtrade row (1 row) for a single closed tf bar.

    The output schema has exactly the same columns as the normalized aggtrade parquet
    written by precompute: [timestamp, symbol, *AGGTRADE_SOURCE_COLUMNS].

    Args:
        events: raw aggTrade events belonging to that bar window ([bar_open_ms, bar_open_ms+tf))
                (Binance combined-stream "data" payloads).
        symbol: e.g. "BTCUSDT".
        bar_open_ms: bar open in ms; must be an exact multiple of timeframe_ms (epoch-aligned).
        timeframe_ms: 300000 (5m) .. 14400000 (4h).
    """
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise LiveAggregatorError("symbol is required")
    if not _is_bar_aligned(bar_open_ms, timeframe_ms):
        raise LiveAggregatorError(
            f"bar_open_ms ({bar_open_ms}) is not aligned with timeframe_ms ({timeframe_ms})"
        )

    fmap = dict(_AGGTRADE_FIELDS)
    if field_map:
        fmap.update(field_map)

    work = _aggtrade_work_from_events(
        events,
        bar_open_ms=int(bar_open_ms),
        timeframe_ms=int(timeframe_ms),
        field_map=fmap,
    )

    # day_start_ms=bar_open_ms => row 0 of the grid is exactly this bar; all
    # trades fall into the same bucket (bar_open_ms). The whole-day grid is built but
    # only the bar_open_ms row is taken (the safest path for parity: use the existing
    # function as-is).
    day_frame = _aggregate_prepared_aggtrade(
        work=work,
        symbol=symbol,
        day_start_ms=int(bar_open_ms),
        timeframe_ms=int(timeframe_ms),
    )
    row = day_frame.loc[day_frame["timestamp"] == int(bar_open_ms)].copy()
    if row.empty:
        raise LiveAggregatorError(
            f"Could not build the aggtrade bar (bar_open_ms={bar_open_ms} is not in the grid)"
        )
    # Regardless of empty/filled, bring it to the canonical (filled) column order + dtypes.
    row = row.loc[:, _canonical_aggtrade_columns()].astype(_canonical_aggtrade_dtypes())
    return row.reset_index(drop=True)


def build_klines_1m_bar(
    *,
    kline: Mapping[str, Any],
    symbol: str,
    field_map: Optional[Mapping[str, str]] = None,
) -> pd.DataFrame:
    """Normalized 1m OHLCV row from a single closed 1m kline event.

    Produces exactly the same columns as the klines parquet schema read by the broker
    replay (paper_broker_runner): [timestamp, symbol, price_open, price_high,
    price_low, price_close, price_volume]. `_normalize_kline_frame` is reused.

    `kline`: the "k" field of the Binance @kline_1m payload (open_time=t, open=o,
    high=h, low=l, close=c, volume=v). Only CLOSED candles (k.x==true) should be passed.
    """
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise LiveAggregatorError("symbol is required")

    fmap = {
        "open_time": "t",
        "open": "o",
        "high": "h",
        "low": "l",
        "close": "c",
        "volume": "v",
    }
    if field_map:
        fmap.update(field_map)

    raw = pd.DataFrame(
        {
            "open_time": [kline.get(fmap["open_time"])],
            "open": [kline.get(fmap["open"])],
            "high": [kline.get(fmap["high"])],
            "low": [kline.get(fmap["low"])],
            "close": [kline.get(fmap["close"])],
            "volume": [kline.get(fmap["volume"])],
        }
    )
    out = _normalize_kline_frame(raw, symbol=symbol)
    if out.empty:
        raise LiveAggregatorError("1m kline is empty after normalization (invalid price/volume?)")
    return out.reset_index(drop=True)


def _source_schema():
    """Lazily imports the engine's column authority (rename/column lists)."""
    try:
        from training.feature_plan_pipeline_runner import (
            MARKPRICE_SOURCE_COLUMNS,
            METRICS_SOURCE_COLUMNS,
            METRICS_SOURCE_RENAME,
        )
    except ModuleNotFoundError:
        from engine.training.feature_plan_pipeline_runner import (
            MARKPRICE_SOURCE_COLUMNS,
            METRICS_SOURCE_COLUMNS,
            METRICS_SOURCE_RENAME,
        )
    return METRICS_SOURCE_RENAME, list(METRICS_SOURCE_COLUMNS), list(MARKPRICE_SOURCE_COLUMNS)


def build_markprice_bar(
    *,
    mark_price: Any,
    index_price: Any,
    funding_rate: Any,
    symbol: str,
    bar_open_ms: int,
    timeframe_ms: int,
) -> pd.DataFrame:
    """Markprice row (close sample) for a single closed tf bar.

    The output has the same schema as the base sub-frame produced by `_load_markprice_range`:
    [timestamp(int64), symbol(str), mark_price, index_price, premium_price, funding_rate]
    (float64). premium = mark - index (same as build_markprice_dataset._build_markprice_day_frame).

    Input `mark_price`/`index_price`/`funding_rate`: the markPrice@1s sample at the bar close
    (or the nearest one before it) (fields p / i / r).
    """
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise LiveAggregatorError("symbol is required")
    if not _is_bar_aligned(bar_open_ms, timeframe_ms):
        raise LiveAggregatorError(
            f"bar_open_ms ({bar_open_ms}) is not aligned with timeframe_ms ({timeframe_ms})"
        )
    mp = _to_float(mark_price)
    ip = _to_float(index_price)
    fr = _to_float(funding_rate)
    premium = mp - ip
    return pd.DataFrame(
        {
            "timestamp": pd.Series([int(bar_open_ms)], dtype="int64"),
            "symbol": pd.Series([symbol], dtype="object"),
            "mark_price": pd.Series([mp], dtype="float64"),
            "index_price": pd.Series([ip], dtype="float64"),
            "premium_price": pd.Series([premium], dtype="float64"),
            "funding_rate": pd.Series([fr], dtype="float64"),
        }
    )


def build_metrics_bar(
    *,
    raw_values: Mapping[str, Any],
    symbol: str,
    bar_open_ms: int,
    timeframe_ms: int,
) -> pd.DataFrame:
    """Metrics row for a single closed tf bar (5m REST snapshot -> labeled).

    The output has the same schema as the base sub-frame produced by `_load_metrics_range`:
    [timestamp(int64), symbol(str), metrics_*(float64)].

    `raw_values`: CANONICAL raw metrics fields (METRICS_VALUE_COLUMNS):
        sum_open_interest, sum_open_interest_value, count_toptrader_long_short_ratio,
        sum_toptrader_long_short_ratio, count_long_short_ratio, sum_taker_long_short_vol_ratio
    -> renamed to metrics_* (METRICS_SOURCE_RENAME).

    NOTE: mapping the REST endpoint fields to these canonical names (openInterestHist /
    topLongShortAccountRatio / topLongShortPositionRatio / globalLongShortAccountRatio /
    takerlongshortRatio) is done in the feed/hub layer and must be validated against the real
    Binance daily metrics CSV header (risk of silent corruption). This function only renames and
    labels; it does not assume the mapping.
    """
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise LiveAggregatorError("symbol is required")
    if not _is_bar_aligned(bar_open_ms, timeframe_ms):
        raise LiveAggregatorError(
            f"bar_open_ms ({bar_open_ms}) is not aligned with timeframe_ms ({timeframe_ms})"
        )
    metrics_rename, _metrics_cols, _mark_cols = _source_schema()
    data: Dict[str, Any] = {
        "timestamp": pd.Series([int(bar_open_ms)], dtype="int64"),
        "symbol": pd.Series([symbol], dtype="object"),
    }
    for raw_name, out_name in metrics_rename.items():
        data[out_name] = pd.Series([_to_float(raw_values.get(raw_name))], dtype="float64")
    return pd.DataFrame(data)


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")
