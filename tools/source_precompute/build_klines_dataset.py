from __future__ import annotations

import io
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd

from tools.source_precompute.market_data_paths import (
    normalized_parquet_source_dir,
    raw_csv_source_dir,
)
from tools.source_precompute.build_source_buckets import (
    _discover_day_files,
    _download_all,
    _extract_date_token,
    _first_csv_member,
    _iter_date_tokens,
    _parse_date,
    _write_parquet_atomic,
)


# Binance USD-M futures daily kline CSV column order (for files without a header).
KLINE_COLUMNS: List[str] = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "count",
    "taker_buy_volume",
    "taker_buy_quote_volume",
    "ignore",
]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _build_kline_url(*, symbol: str, timeframe: str, day_token: str) -> str:
    sym = str(symbol).upper().strip()
    tf = str(timeframe).lower().strip()
    return (
        f"https://data.binance.vision/data/futures/um/daily/klines/"
        f"{sym}/{tf}/{sym}-{tf}-{day_token}.zip"
    )


def _build_kline_zip_name(*, symbol: str, timeframe: str, day_token: str) -> str:
    sym = str(symbol).upper().strip()
    tf = str(timeframe).lower().strip()
    return f"{sym}-{tf}-{day_token}.zip"


def _looks_like_header(first_line: str) -> bool:
    """If the first field of the first line is numeric (open_time), there is no header."""
    text = str(first_line or "").strip()
    if not text:
        return True
    first_field = text.split(",")[0].strip().strip('"')
    try:
        float(first_field)
        return False
    except ValueError:
        return True


def _coerce_ms_series(values: pd.Series) -> pd.Series:
    """Normalizes open_time to milliseconds (second/us/ns inputs are tolerated)."""
    nums = pd.to_numeric(values, errors="coerce")
    out = nums.copy()
    abs_nums = nums.abs()
    ns_mask = abs_nums >= 1e17
    us_mask = (abs_nums >= 1e14) & (abs_nums < 1e17)
    sec_mask = abs_nums < 1e11
    out = out.where(~ns_mask, nums / 1_000_000.0)
    out = out.where(~us_mask, nums / 1_000.0)
    out = out.where(~sec_mask, nums * 1_000.0)
    return out


def _read_kline_day(path: Path) -> pd.DataFrame:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            member = _first_csv_member(zf, path)
            data = zf.read(member)
    else:
        data = path.read_bytes()

    first_line = data.split(b"\n", 1)[0].decode("utf-8", errors="replace")
    buffer = io.BytesIO(data)

    if _looks_like_header(first_line):
        df = pd.read_csv(buffer)
        df.columns = [str(col).strip().lower() for col in df.columns]
    else:
        df = pd.read_csv(buffer, header=None, names=KLINE_COLUMNS)
    return df


def _normalize_kline_frame(df: pd.DataFrame, *, symbol: str) -> pd.DataFrame:
    required = ["open_time", "open", "high", "low", "close"]
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"Kline CSV is missing required columns: {missing}, available={list(df.columns)}")

    volume_col = "volume" if "volume" in df.columns else None
    out = pd.DataFrame(
        {
            "timestamp": _coerce_ms_series(df["open_time"]),
            "symbol": str(symbol).upper().strip(),
            "price_open": pd.to_numeric(df["open"], errors="coerce"),
            "price_high": pd.to_numeric(df["high"], errors="coerce"),
            "price_low": pd.to_numeric(df["low"], errors="coerce"),
            "price_close": pd.to_numeric(df["close"], errors="coerce"),
            "price_volume": (
                pd.to_numeric(df[volume_col], errors="coerce") if volume_col else 0.0
            ),
        }
    )
    out = out.replace([np.inf, -np.inf], np.nan)
    out = out.dropna(subset=["timestamp", "price_open", "price_high", "price_low", "price_close"]).copy()
    out = out[(out["timestamp"] > 0) & (out["price_close"] > 0.0)].copy()
    out = out[(out["price_high"] > 0.0) & (out["price_low"] > 0.0)].copy()
    out["timestamp"] = out["timestamp"].round().astype("int64")
    out["price_volume"] = pd.to_numeric(out["price_volume"], errors="coerce").fillna(0.0)
    out = out.sort_values("timestamp", kind="mergesort").drop_duplicates(subset=["timestamp"], keep="last")
    return out.reset_index(drop=True)


def _build_download_jobs(
    *,
    symbol: str,
    timeframe: str,
    day_tokens: List[str],
    csv_dir: Path,
) -> List[Tuple[str, Path]]:
    jobs: List[Tuple[str, Path]] = []
    for day in day_tokens:
        zip_name = _build_kline_zip_name(symbol=symbol, timeframe=timeframe, day_token=day)
        zip_path = csv_dir / zip_name
        csv_path = csv_dir / f"{zip_path.stem}.csv"
        if csv_path.exists() or zip_path.exists():
            continue
        url = _build_kline_url(symbol=symbol, timeframe=timeframe, day_token=day)
        jobs.append((url, zip_path))
    return jobs


def run_klines_dataset(
    *,
    symbol: str,
    start_date: str,
    end_date: str,
    timeframe: str = "1m",
    use_existing_csv: bool = False,
    concurrency: int = 8,
    timeout_sec: int = 300,
) -> int:
    import asyncio

    symbol = str(symbol).upper().strip()
    timeframe = str(timeframe).lower().strip()
    if not symbol:
        raise ValueError("symbol must not be empty")
    if not timeframe:
        raise ValueError("timeframe must not be empty")

    start_dt = _parse_date(str(start_date))
    end_dt = _parse_date(str(end_date))
    if start_dt > end_dt:
        raise ValueError("start-date must not be later than end-date")
    day_tokens = _iter_date_tokens(start_dt, end_dt)

    csv_dir = raw_csv_source_dir(
        repo_root=_repo_root(),
        symbol=symbol,
        source="klines",
        timeframe=timeframe,
    )
    csv_dir.mkdir(parents=True, exist_ok=True)
    out_dir = normalized_parquet_source_dir(
        repo_root=_repo_root(),
        symbol=symbol,
        source="klines",
        timeframe=timeframe,
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    print(
        f"[INFO] Klines precompute starting - symbol={symbol}, timeframe={timeframe}, "
        f"range={start_dt}..{end_dt}, csv_dir={csv_dir}, out_dir={out_dir}"
    )

    if not use_existing_csv:
        jobs = _build_download_jobs(
            symbol=symbol,
            timeframe=timeframe,
            day_tokens=day_tokens,
            csv_dir=csv_dir,
        )
        stats = asyncio.run(
            _download_all(jobs=jobs, concurrency=int(concurrency), timeout_sec=int(timeout_sec))
        )
        print(
            f"[INFO] Download completed - requested={stats.requested}, downloaded={stats.downloaded}, "
            f"skipped_existing={stats.skipped_existing}, failed={stats.failed}"
        )
        if stats.failed > 0:
            raise RuntimeError(f"Klines download error - failed={stats.failed}")
    else:
        print("[INFO] --use-existing-csv active: download skipped.")

    input_files = _discover_day_files(
        in_dir=csv_dir,
        stem_pattern=f"{symbol}-{timeframe}-*",
        start_dt=start_dt,
        end_dt=end_dt,
    )
    if not input_files:
        raise ValueError(f"No klines daily files found: {csv_dir} ({start_dt}..{end_dt})")

    processed = 0
    failed = 0
    rows_out_total = 0
    for path in input_files:
        date_token = _extract_date_token(path.name)
        try:
            raw = _read_kline_day(path)
            out_df = _normalize_kline_frame(raw, symbol=symbol)
            if out_df.empty:
                raise ValueError("empty frame after normalization")
            out_name = f"{symbol}-klines-{timeframe}-{date_token}.parquet"
            _write_parquet_atomic(out_df, out_dir / out_name)
            processed += 1
            rows_out_total += int(len(out_df))
            print(f"[OK] {path.name} -> {out_name}, rows={len(out_df)}")
        except Exception as exc:
            failed += 1
            print(f"[ERR] file={path.name}, reason={exc}")

    elapsed = time.perf_counter() - started
    print(
        f"[INFO] Klines completed - processed={processed}, failed={failed}, "
        f"rows_out={rows_out_total}, sec={elapsed:.3f}"
    )
    return 0 if failed == 0 else 2
