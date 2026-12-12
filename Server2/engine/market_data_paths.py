"""Resolves the locations of the normalized market data parquet files.

This module reproduces, inside the engine, the canonical path scheme from
tools/source_precompute/market_data_paths.py. Because the engine code is mounted
into Docker at runtime and the tools/ folder is not guaranteed to exist in the
container, the path logic is kept inside the engine itself.

Scheme:
    {REPO_ROOT}/artifacts/datasets/market_data/normalized/parquet/
        {asset_class}/{exchange}/{SYMBOL}/{source}/{timeframe}/
        {SYMBOL}-{source}-{timeframe}-{YYYY-MM-DD}.parquet
"""

from __future__ import annotations

import re
from pathlib import Path

try:
    from settings import REPO_ROOT
except ModuleNotFoundError:
    from engine.settings import REPO_ROOT


DEFAULT_ASSET_CLASS = "crypto"
DEFAULT_EXCHANGE = "binance"

# Supported timeframe -> bar duration (ms). To add a new timeframe later,
# adding a line to this map is all that is needed.
TIMEFRAME_TO_MS = {
    "5m": 5 * 60 * 1000,
    "15m": 15 * 60 * 1000,
    "30m": 30 * 60 * 1000,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
}


def _safe_path_token(raw: str, *, uppercase: bool = False, lowercase: bool = False) -> str:
    text = str(raw or "").strip()
    if uppercase:
        text = text.upper()
    if lowercase:
        text = text.lower()
    out = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    return out or "unknown"


def market_data_root(repo_root: Path) -> Path:
    return Path(repo_root).resolve() / "artifacts" / "datasets" / "market_data"


def normalized_parquet_exchange_root(
    *,
    repo_root: Path,
    asset_class: str = DEFAULT_ASSET_CLASS,
    exchange: str = DEFAULT_EXCHANGE,
) -> Path:
    return (
        market_data_root(repo_root)
        / "normalized"
        / "parquet"
        / _safe_path_token(asset_class, lowercase=True)
        / _safe_path_token(exchange, lowercase=True)
    )


def normalized_parquet_source_dir(
    *,
    symbol: str,
    source: str,
    timeframe: str,
    repo_root: Path = REPO_ROOT,
    asset_class: str = DEFAULT_ASSET_CLASS,
    exchange: str = DEFAULT_EXCHANGE,
) -> Path:
    """Returns the normalized parquet source folder.

    source: aggtrade | metrics | markprice
    """
    if not str(timeframe or "").strip():
        raise ValueError("timeframe is required")
    return (
        normalized_parquet_exchange_root(
            repo_root=repo_root,
            asset_class=asset_class,
            exchange=exchange,
        )
        / _safe_path_token(symbol, uppercase=True)
        / _safe_path_token(source, lowercase=True)
        / _safe_path_token(timeframe, lowercase=True)
    )


def normalized_parquet_filename(
    *,
    symbol: str,
    source: str,
    timeframe: str,
    date_token: str,
) -> str:
    """Returns the daily parquet file name.

    Example: BTCUSDT-aggtrade-5m-2025-01-01.parquet
    """
    sym = _safe_path_token(symbol, uppercase=True)
    src = _safe_path_token(source, lowercase=True)
    tf = _safe_path_token(timeframe, lowercase=True)
    return f"{sym}-{src}-{tf}-{date_token}.parquet"


def timeframe_to_ms(timeframe: str) -> int:
    """Converts a timeframe label to the bar duration (ms)."""
    key = str(timeframe or "").strip().lower()
    if key not in TIMEFRAME_TO_MS:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    return TIMEFRAME_TO_MS[key]
