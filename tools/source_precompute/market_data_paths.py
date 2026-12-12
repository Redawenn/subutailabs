from __future__ import annotations

import re
from pathlib import Path
from typing import Optional


DEFAULT_ASSET_CLASS = "crypto"
DEFAULT_EXCHANGE = "binance"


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


def raw_csv_exchange_root(
    *,
    repo_root: Path,
    asset_class: str = DEFAULT_ASSET_CLASS,
    exchange: str = DEFAULT_EXCHANGE,
) -> Path:
    return (
        market_data_root(repo_root)
        / "raw"
        / "csv"
        / _safe_path_token(asset_class, lowercase=True)
        / _safe_path_token(exchange, lowercase=True)
    )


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


def raw_csv_source_dir(
    *,
    repo_root: Path,
    symbol: str,
    source: str,
    timeframe: Optional[str] = None,
    asset_class: str = DEFAULT_ASSET_CLASS,
    exchange: str = DEFAULT_EXCHANGE,
) -> Path:
    source_key = _safe_path_token(source, lowercase=True)
    symbol_key = _safe_path_token(symbol, uppercase=True)
    base = raw_csv_exchange_root(
        repo_root=repo_root,
        asset_class=asset_class,
        exchange=exchange,
    ) / symbol_key / source_key

    if source_key in {"aggtrade", "metrics"}:
        return base / "daily"
    if source_key in {"markprice", "indexprice", "klines"}:
        if timeframe is None or not str(timeframe).strip():
            raise ValueError(f"timeframe is required: source={source_key}")
        return base / _safe_path_token(str(timeframe), lowercase=True)
    if source_key == "fundingrate":
        return base / "monthly"
    raise ValueError(f"Unsupported raw csv source: {source}")


def normalized_parquet_source_dir(
    *,
    repo_root: Path,
    symbol: str,
    source: str,
    timeframe: str,
    asset_class: str = DEFAULT_ASSET_CLASS,
    exchange: str = DEFAULT_EXCHANGE,
) -> Path:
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
