from __future__ import annotations

import asyncio
import csv
import io
import os
import re
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import aiohttp
import numpy as np
import pandas as pd

try:
    import pyarrow.csv as pacsv
except Exception:
    pacsv = None

from tools.source_precompute.market_data_paths import (
    normalized_parquet_exchange_root,
    normalized_parquet_source_dir,
    raw_csv_exchange_root,
    raw_csv_source_dir,
)


DAY_MS = 24 * 60 * 60 * 1000
EPS = 1e-9
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
UNKNOWN_SYMBOL = "UNKNOWN"

DEFAULT_TIMEFRAMES: List[str] = ["5m", "15m", "30m", "1h", "4h"]

METRICS_REPAIR_COLUMNS: List[str] = [
    "sum_open_interest",
    "sum_open_interest_value",
    "count_toptrader_long_short_ratio",
    "sum_toptrader_long_short_ratio",
    "count_long_short_ratio",
    "sum_taker_long_short_vol_ratio",
]
METRICS_REQUIRED_POSITIVE: set[str] = {
    "sum_open_interest",
    "sum_open_interest_value",
}

METRICS_OUTPUT_COLUMNS: List[str] = [
    "event_time",
    "symbol",
    "sum_open_interest",
    "sum_open_interest_value",
    "count_toptrader_long_short_ratio",
    "sum_toptrader_long_short_ratio",
    "count_long_short_ratio",
    "sum_taker_long_short_vol_ratio",
]
METRICS_VALUE_COLUMNS: List[str] = METRICS_OUTPUT_COLUMNS[2:]
METRICS_BASE_TIMEFRAME_MS = 5 * 60_000


@dataclass
class RunStats:
    source: str
    files_total: int = 0
    files_processed: int = 0
    files_skipped: int = 0
    files_failed: int = 0
    rows_in: int = 0
    rows_out: int = 0


@dataclass
class DownloadStats:
    requested: int = 0
    downloaded: int = 0
    skipped_existing: int = 0
    failed: int = 0


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _parquet_root() -> Path:
    return normalized_parquet_exchange_root(repo_root=_repo_root())


def _csv_root() -> Path:
    return raw_csv_exchange_root(repo_root=_repo_root())


def _parse_date(raw: str) -> date:
    text = str(raw).strip()
    for fmt in ("%d.%m.%Y", "%d:%m:%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: {raw}. Expected: DD.MM.YYYY or YYYY-MM-DD")


def _iter_date_tokens(start_dt: date, end_dt: date) -> List[str]:
    out: List[str] = []
    cursor = start_dt
    while cursor <= end_dt:
        out.append(cursor.strftime("%Y-%m-%d"))
        cursor += timedelta(days=1)
    return out


def _normalize_timeframes(raw: Any) -> List[str]:
    if isinstance(raw, str):
        tokens = [tok.strip().lower() for tok in raw.split(",")]
    elif isinstance(raw, (list, tuple)):
        tokens = [str(tok).strip().lower() for tok in raw]
    else:
        raise ValueError(f"Invalid timeframes: {raw}")
    out: List[str] = []
    seen = set()
    for tok in tokens:
        if not tok or tok in seen:
            continue
        seen.add(tok)
        out.append(tok)
    if not out:
        raise ValueError("At least one timeframe is required")
    return out


def _parse_timeframe_to_ms(timeframe: str) -> int:
    raw = str(timeframe or "").strip().lower()
    match = re.fullmatch(r"(\d+)\s*([mhd])", raw)
    if match is None:
        raise ValueError("Invalid timeframe format. Examples: 5m, 15m, 1h")
    value = int(match.group(1))
    unit = str(match.group(2))
    if value <= 0:
        raise ValueError("timeframe must be positive")
    if unit == "m":
        ms = value * 60_000
    elif unit == "h":
        ms = value * 60 * 60_000
    elif unit == "d":
        ms = value * DAY_MS
    else:
        raise ValueError(f"Unsupported timeframe unit: {unit}")
    if DAY_MS % ms != 0:
        raise ValueError("timeframe must divide a day evenly (e.g. 1m, 5m, 15m, 30m, 1h, 4h, 1d)")
    return int(ms)


def _build_source_daily_url(*, source: str, symbol: str, day_token: str) -> str:
    source_key = str(source).strip().lower()
    sym = str(symbol).upper().strip()
    if source_key == "aggtrade":
        return (
            f"https://data.binance.vision/data/futures/um/daily/aggTrades/"
            f"{sym}/{sym}-aggTrades-{day_token}.zip"
        )
    if source_key == "metrics":
        return (
            f"https://data.binance.vision/data/futures/um/daily/metrics/"
            f"{sym}/{sym}-metrics-{day_token}.zip"
        )
    raise ValueError(f"Unsupported source download: {source}")


def _build_source_zip_name(*, source: str, symbol: str, day_token: str) -> str:
    source_key = str(source).strip().lower()
    sym = str(symbol).upper().strip()
    if source_key == "aggtrade":
        return f"{sym}-aggTrades-{day_token}.zip"
    if source_key == "metrics":
        return f"{sym}-metrics-{day_token}.zip"
    raise ValueError(f"Unsupported source download: {source}")


async def _download_one(
    *,
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    url: str,
    target: Path,
) -> Tuple[bool, str]:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return True, "skipped_existing"

    async with sem:
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return False, f"HTTP {resp.status}"
                with target.open("wb") as handle:
                    async for chunk in resp.content.iter_chunked(64 * 1024):
                        handle.write(chunk)
            return True, "downloaded"
        except Exception as exc:
            return False, str(exc)


async def _download_all(
    *,
    jobs: List[Tuple[str, Path]],
    concurrency: int,
    timeout_sec: int,
) -> DownloadStats:
    stats = DownloadStats(requested=len(jobs))
    if not jobs:
        return stats

    sem = asyncio.Semaphore(max(1, int(concurrency)))
    timeout = aiohttp.ClientTimeout(total=int(timeout_sec))

    async with aiohttp.ClientSession(timeout=timeout) as session:
        tasks = [
            _download_one(session=session, sem=sem, url=url, target=target)
            for url, target in jobs
        ]
        results = await asyncio.gather(*tasks)

    for ok, reason in results:
        if ok and reason == "downloaded":
            stats.downloaded += 1
        elif ok and reason == "skipped_existing":
            stats.skipped_existing += 1
        else:
            stats.failed += 1
    return stats


def _build_download_jobs_for_source(
    *,
    source: str,
    symbol: str,
    day_tokens: List[str],
    csv_dir: Path,
) -> List[Tuple[str, Path]]:
    jobs: List[Tuple[str, Path]] = []
    for day in day_tokens:
        zip_name = _build_source_zip_name(source=source, symbol=symbol, day_token=day)
        zip_path = csv_dir / zip_name
        csv_path = csv_dir / f"{zip_path.stem}.csv"
        # If an already extracted CSV exists, the download is unnecessary.
        if csv_path.exists():
            continue
        url = _build_source_daily_url(source=source, symbol=symbol, day_token=day)
        jobs.append((url, zip_path))
    return jobs


def _maybe_download_source_zips(
    *,
    source: str,
    symbol: str,
    day_tokens: List[str],
    use_existing_csv: bool,
    concurrency: int,
    timeout_sec: int,
):
    source_key = str(source).strip().lower()
    in_dir = raw_csv_source_dir(
        repo_root=_repo_root(),
        symbol=symbol,
        source=source_key,
    )
    in_dir.mkdir(parents=True, exist_ok=True)

    if use_existing_csv:
        print(f"[INFO] --use-existing-csv active: download skipped for source={source_key}.")
        return

    jobs = _build_download_jobs_for_source(
        source=source_key,
        symbol=symbol,
        day_tokens=day_tokens,
        csv_dir=in_dir,
    )
    stats = asyncio.run(
        _download_all(
            jobs=jobs,
            concurrency=int(concurrency),
            timeout_sec=int(timeout_sec),
        )
    )
    print(
        f"[INFO] Download completed - source={source_key}, requested={stats.requested}, "
        f"downloaded={stats.downloaded}, skipped_existing={stats.skipped_existing}, failed={stats.failed}"
    )
    if stats.failed > 0:
        raise RuntimeError(f"Errors occurred during the download step - source={source_key}, failed={stats.failed}")


def _extract_date_token(file_name: str) -> str:
    match = DATE_RE.search(str(file_name))
    return str(match.group(1)) if match else ""


def _date_key_for_sort(file_name: str) -> Tuple[str, str]:
    return (_extract_date_token(file_name), str(file_name))


def _file_name_in_date_range(*, file_name: str, start_dt: date, end_dt: date) -> bool:
    token = _extract_date_token(file_name)
    if not token:
        return False
    try:
        file_dt = datetime.strptime(token, "%Y-%m-%d").date()
    except ValueError:
        return False
    return start_dt <= file_dt <= end_dt


def _symbol_from_file_name(file_name: str) -> str:
    stem = str(file_name).replace(".parquet", "").replace(".csv", "").replace(".zip", "")
    head = stem.split("-")[0].strip().upper()
    return head or "BTCUSDT"


def _day_start_ms_from_file_name(file_name: str) -> int:
    token = _extract_date_token(file_name)
    if not token:
        raise ValueError(f"Date token not found: {file_name}")
    dt = datetime.strptime(token, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _write_parquet_atomic(df: pd.DataFrame, output_path: Path):
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    df.to_parquet(tmp_path, index=False, engine="pyarrow")
    tmp_path.replace(output_path)


def _pick_column(columns: Iterable[str], candidates: List[str]) -> Optional[str]:
    lower_map = {str(col).lower(): str(col) for col in columns}
    for candidate in candidates:
        key = str(candidate).lower()
        if key in lower_map:
            return lower_map[key]
    return None


def _to_numeric(series: pd.Series, default: float = 0.0) -> pd.Series:
    out = pd.to_numeric(series, errors="coerce")
    out = out.where(np.isfinite(out), np.nan)
    return out.fillna(default)


def _to_bool_series(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False).astype(bool)
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce").fillna(0).astype(np.float64) != 0.0
    normalized = series.astype(str).str.strip().str.lower()
    return normalized.isin({"1", "true", "t", "yes", "y"})


def _parse_time_series_to_ms(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        out = pd.to_numeric(series, errors="coerce")
        return out.where(np.isfinite(out), np.nan)
    ts = pd.to_datetime(series, errors="coerce", utc=True)
    try:
        # The pyarrow parser may produce timestamp[s]; the unit is pinned for int64 epoch ns.
        ts = ts.dt.as_unit("ns")
    except Exception:
        pass
    ms = (ts.astype("int64") // 1_000_000).astype("float64")
    ms = pd.Series(ms, index=series.index)
    return ms.where(ts.notna(), np.nan)


# ---------------------------------------------------------------------------
# CSV/ZIP reading helpers
# ---------------------------------------------------------------------------


def _first_csv_member(zf: zipfile.ZipFile, zip_path: Path) -> str:
    members = [name for name in zf.namelist() if str(name).lower().endswith(".csv")]
    if not members:
        raise ValueError(f"No CSV inside the ZIP: {zip_path.name}")
    return members[0]


def _read_csv_header(path: Path) -> List[str]:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            member = _first_csv_member(zf, path)
            with zf.open(member) as fh:
                line = fh.readline().decode("utf-8", errors="replace")
    else:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            line = fh.readline()
    line = line.strip("\r\n")
    if not line:
        return []
    return [str(col).strip() for col in next(csv.reader([line]))]


def _read_csv_table(fh, usecols: List[str]) -> pd.DataFrame:
    if pacsv is not None:
        convert = pacsv.ConvertOptions(include_columns=list(usecols))
        table = pacsv.read_csv(fh, convert_options=convert)
        return table.to_pandas()
    return pd.read_csv(fh, usecols=list(usecols))


def _read_csv_frame(path: Path, usecols: List[str]) -> pd.DataFrame:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path, "r") as zf:
            member = _first_csv_member(zf, path)
            try:
                with zf.open(member) as fh:
                    return _read_csv_table(fh, usecols)
            except Exception:
                # If the stream cannot be read, try via an in-memory buffer.
                buffer = io.BytesIO(zf.read(member))
                try:
                    return _read_csv_table(buffer, usecols)
                except Exception:
                    buffer.seek(0)
                    return pd.read_csv(buffer, usecols=list(usecols))
    try:
        return _read_csv_table(str(path), usecols)
    except Exception:
        return pd.read_csv(path, usecols=list(usecols))


def _discover_day_files(*, in_dir: Path, stem_pattern: str, start_dt: date, end_dt: date) -> List[Path]:
    by_date: Dict[str, Path] = {}
    for suffix in (".zip", ".csv"):
        for path in sorted(in_dir.glob(f"{stem_pattern}{suffix}"), key=lambda p: _date_key_for_sort(p.name)):
            if not _file_name_in_date_range(file_name=path.name, start_dt=start_dt, end_dt=end_dt):
                continue
            token = _extract_date_token(path.name)
            # If a CSV exists for the same day, the CSV is preferred (no decompression cost).
            if token in by_date and by_date[token].suffix.lower() == ".csv":
                continue
            if token in by_date and path.suffix.lower() != ".csv":
                continue
            by_date[token] = path
    return [by_date[token] for token in sorted(by_date.keys())]


# ---------------------------------------------------------------------------
# Metrics repair
# ---------------------------------------------------------------------------


def _normalize_symbol(value: object) -> str:
    raw = str(value).upper().strip()
    return raw if raw else UNKNOWN_SYMBOL


def _metrics_value_is_valid(*, column: str, value: object) -> bool:
    try:
        parsed = float(value)
    except Exception:
        return False
    if not np.isfinite(parsed):
        return False
    if column in METRICS_REQUIRED_POSITIVE:
        return parsed > 0.0
    return parsed >= 0.0


def _prepare_metrics_repair_frame(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    if "symbol" not in out.columns:
        out["symbol"] = UNKNOWN_SYMBOL
    out["symbol"] = out["symbol"].map(_normalize_symbol)
    for col in METRICS_REPAIR_COLUMNS:
        if col not in out.columns:
            out[col] = np.nan
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.replace([np.inf, -np.inf], np.nan)
    return out


def _repair_metrics_frame(
    *,
    frame: pd.DataFrame,
    carry_by_symbol: Dict[str, Dict[str, Optional[float]]],
) -> Tuple[pd.DataFrame, Dict[str, Dict[str, Optional[float]]], int, int]:
    if frame.empty:
        return frame, carry_by_symbol, 0, 0

    out = _prepare_metrics_repair_frame(frame)
    symbol_idx = out.columns.get_loc("symbol")
    value_idx = {col: out.columns.get_loc(col) for col in METRICS_REPAIR_COLUMNS}

    changed_rows_mask = np.zeros(len(out), dtype=bool)
    changed_cells = 0

    for row_idx in range(len(out)):
        symbol = str(out.iat[row_idx, symbol_idx])
        symbol_state = carry_by_symbol.setdefault(symbol, {col: None for col in METRICS_REPAIR_COLUMNS})

        for col in METRICS_REPAIR_COLUMNS:
            current = out.iat[row_idx, value_idx[col]]
            if _metrics_value_is_valid(column=col, value=current):
                symbol_state[col] = float(current)
                continue

            prev = symbol_state.get(col)
            if prev is None:
                continue

            out.iat[row_idx, value_idx[col]] = float(prev)
            changed_cells += 1
            changed_rows_mask[row_idx] = True

    changed_rows = int(changed_rows_mask.sum())
    return out, carry_by_symbol, changed_rows, changed_cells


# ---------------------------------------------------------------------------
# Aggtrade aggregation
# ---------------------------------------------------------------------------


def _bucket_grid(*, day_start_ms: int, timeframe_ms: int, symbol: str) -> pd.DataFrame:
    timestamps = np.arange(day_start_ms, day_start_ms + DAY_MS, timeframe_ms, dtype=np.int64)
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "symbol": pd.Series([symbol] * len(timestamps), dtype="string"),
        }
    )


def _cast_common(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce").fillna(0).astype(np.int64)
    out["symbol"] = out["symbol"].astype(str).str.upper().str.strip()
    return out


def _attach_empty_aggtrade_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    float_cols = [
        "price_volume",
        "quote_volume",
        "taker_buy_base",
        "taker_buy_quote",
        "vwap",
        "price_open",
        "price_high",
        "price_low",
        "price_close",
        "price_std",
        "qty_mean",
        "qty_std",
        "qty_p90",
        "qty_p99",
        "max_qty",
        "sell_qty",
        "taker_imbalance",
        "early_buy_qty",
        "early_sell_qty",
        "late_buy_qty",
        "late_sell_qty",
        "large_trade_ratio",
    ]
    int_cols = ["trade_count", "first_event_ts", "last_event_ts", "event_span_ms", "has_trade"]
    for col in float_cols:
        if col not in out.columns:
            out[col] = 0.0
        out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0).astype(np.float64)
    for col in int_cols:
        if col not in out.columns:
            out[col] = 0
    return out


@dataclass
class AggtradeWork:
    """Timeframe-independent, day-filtered and sorted numpy columns.

    Separate 1D arrays are kept instead of a DataFrame; this fully avoids pandas
    consolidating same-dtype columns into one huge 2D block (a single allocation of
    hundreds of MB on large days).
    """

    ts: np.ndarray
    price: np.ndarray
    qty: np.ndarray
    notional: np.ndarray
    trade_count_raw: np.ndarray
    buy_qty: np.ndarray
    sell_qty: np.ndarray
    buy_notional: np.ndarray

    @property
    def empty(self) -> bool:
        return self.ts.size == 0


_EMPTY_AGGTRADE_WORK = AggtradeWork(
    ts=np.empty(0, dtype=np.int64),
    price=np.empty(0, dtype=np.float64),
    qty=np.empty(0, dtype=np.float64),
    notional=np.empty(0, dtype=np.float64),
    trade_count_raw=np.empty(0, dtype=np.float64),
    buy_qty=np.empty(0, dtype=np.float64),
    sell_qty=np.empty(0, dtype=np.float64),
    buy_notional=np.empty(0, dtype=np.float64),
)


def _column_to_float64(raw: Any) -> np.ndarray:
    series = raw if isinstance(raw, pd.Series) else pd.Series(raw)
    out = pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64, copy=False)
    return out


def _column_to_bool(raw: Any) -> np.ndarray:
    series = raw if isinstance(raw, pd.Series) else pd.Series(raw)
    return _to_bool_series(series).to_numpy(dtype=bool, copy=False)


def _prepare_aggtrade_work(*, input_path: Path) -> Tuple[AggtradeWork, int, str, int]:
    """Parses a daily aggTrade file once and produces timeframe-independent work data."""
    source_symbol = _symbol_from_file_name(input_path.name)
    day_start_ms = _day_start_ms_from_file_name(input_path.name)
    day_end_ms = day_start_ms + DAY_MS

    sample_cols = _read_csv_header(input_path)
    ts_col = _pick_column(sample_cols, ["transact_time", "T", "E", "event_time", "ts_ms", "time"])
    price_col = _pick_column(sample_cols, ["price", "p", "mark_price"])
    qty_col = _pick_column(sample_cols, ["quantity", "q", "qty", "volume"])
    maker_col = _pick_column(sample_cols, ["is_buyer_maker", "m"])
    first_id_col = _pick_column(sample_cols, ["first_trade_id", "f"])
    last_id_col = _pick_column(sample_cols, ["last_trade_id", "l"])
    agg_id_col = _pick_column(sample_cols, ["agg_trade_id", "a"])
    read_cols = [
        col
        for col in [ts_col, price_col, qty_col, maker_col, first_id_col, last_id_col, agg_id_col]
        if col is not None
    ]

    if ts_col is None or price_col is None or qty_col is None:
        raise ValueError(f"aggTrade CSV is missing required columns (ts/price/qty). file={input_path.name}, cols={sample_cols}")

    raw = _read_csv_frame(input_path, read_cols)
    rows_in = int(len(raw))
    if raw.empty:
        return _EMPTY_AGGTRADE_WORK, rows_in, source_symbol, day_start_ms

    ts = _column_to_float64(raw[ts_col])
    price = _column_to_float64(raw[price_col])
    qty = _column_to_float64(raw[qty_col])
    maker = _column_to_bool(raw[maker_col]) if maker_col is not None else np.zeros(rows_in, dtype=bool)

    if first_id_col is not None and last_id_col is not None:
        first_id = _column_to_float64(raw[first_id_col])
        last_id = _column_to_float64(raw[last_id_col])
        valid_ids = np.isfinite(first_id) & np.isfinite(last_id) & (last_id >= first_id)
        trade_count_raw = np.where(valid_ids, np.maximum(1.0, last_id - first_id + 1.0), 1.0)
        del first_id, last_id, valid_ids
    else:
        trade_count_raw = np.ones(rows_in, dtype=np.float64)

    if agg_id_col is not None:
        agg_id = _column_to_float64(raw[agg_id_col])
        agg_id = np.where(np.isfinite(agg_id), agg_id, -1.0).astype(np.int64)
    else:
        agg_id = None

    del raw

    mask = (
        np.isfinite(ts)
        & (ts > 0)
        & np.isfinite(price)
        & (price > 0)
        & np.isfinite(qty)
        & (qty > 0)
        & (ts >= day_start_ms)
        & (ts < day_end_ms)
    )
    if not mask.any():
        return _EMPTY_AGGTRADE_WORK, rows_in, source_symbol, day_start_ms

    ts = ts[mask].astype(np.int64)
    price = price[mask]
    qty = qty[mask]
    maker = maker[mask]
    trade_count_raw = trade_count_raw[mask]
    if agg_id is not None:
        agg_id = agg_id[mask]
    del mask

    # The in-bucket order is the same for every timeframe: ts (+agg_id) is enough (stable).
    if agg_id is not None:
        order = np.lexsort((agg_id, ts))
        del agg_id
    else:
        order = np.argsort(ts, kind="stable")
    ts = ts[order]
    price = price[order]
    qty = qty[order]
    maker = maker[order]
    trade_count_raw = trade_count_raw[order]
    del order

    notional = price * qty
    buy_qty = np.where(maker, 0.0, qty)
    sell_qty = qty - buy_qty
    buy_notional = np.where(maker, 0.0, notional)
    del maker

    work = AggtradeWork(
        ts=ts,
        price=price,
        qty=qty,
        notional=notional,
        trade_count_raw=trade_count_raw,
        buy_qty=buy_qty,
        sell_qty=sell_qty,
        buy_notional=buy_notional,
    )
    return work, rows_in, source_symbol, day_start_ms


def _aggregate_prepared_aggtrade(
    *,
    work: AggtradeWork,
    symbol: str,
    day_start_ms: int,
    timeframe_ms: int,
) -> pd.DataFrame:
    grid = _bucket_grid(day_start_ms=day_start_ms, timeframe_ms=timeframe_ms, symbol=symbol)
    if work.empty:
        return _cast_common(_attach_empty_aggtrade_columns(grid.copy()))

    # Since ts is sorted, buckets are contiguous ranges; instead of groupby they are
    # aggregated with reduceat without huge temporary frames.
    bucket = (work.ts // timeframe_ms) * timeframe_ms
    starts = np.flatnonzero(np.r_[True, bucket[1:] != bucket[:-1]])
    ends = np.r_[starts[1:], bucket.size]
    counts = (ends - starts).astype(np.float64)
    bucket_ts = bucket[starts]

    def _sum(arr: np.ndarray) -> np.ndarray:
        return np.add.reduceat(arr, starts)

    price_volume = _sum(work.qty)
    quote_volume = _sum(work.notional)
    taker_buy_base = _sum(work.buy_qty)
    taker_buy_quote = _sum(work.buy_notional)
    sell_qty = _sum(work.sell_qty)
    trade_count = _sum(work.trade_count_raw)
    price_open = work.price[starts]
    price_close = work.price[ends - 1]
    price_high = np.maximum.reduceat(work.price, starts)
    price_low = np.minimum.reduceat(work.price, starts)
    first_event_ts = work.ts[starts]
    last_event_ts = work.ts[ends - 1]
    qty_mean = price_volume / counts
    max_qty = np.maximum.reduceat(work.qty, starts)

    split_ms = timeframe_ms // 2
    early = (work.ts - bucket) < split_ms
    early_buy_qty = _sum(np.where(early, work.buy_qty, 0.0))
    early_sell_qty = _sum(np.where(early, work.sell_qty, 0.0))
    late_buy_qty = _sum(np.where(early, 0.0, work.buy_qty))
    late_sell_qty = _sum(np.where(early, 0.0, work.sell_qty))
    del early, bucket

    # std/quantile are computed on a per-bucket slice (view); identical to the old pandas
    # groupby results (np.std ddof=0, np.quantile linear).
    n_buckets = starts.size
    price_std = np.empty(n_buckets, dtype=np.float64)
    qty_std = np.empty(n_buckets, dtype=np.float64)
    qty_p90 = np.empty(n_buckets, dtype=np.float64)
    qty_p99 = np.empty(n_buckets, dtype=np.float64)
    large_sum = np.empty(n_buckets, dtype=np.float64)
    for i in range(n_buckets):
        a = starts[i]
        b = ends[i]
        price_slice = work.price[a:b]
        qty_slice = work.qty[a:b]
        price_std[i] = float(np.std(price_slice))
        qty_std[i] = float(np.std(qty_slice))
        p90 = float(np.quantile(qty_slice, 0.90))
        qty_p90[i] = p90
        qty_p99[i] = float(np.quantile(qty_slice, 0.99))
        large_sum[i] = float(qty_slice[qty_slice >= p90].sum())

    base = pd.DataFrame(
        {
            "timestamp": bucket_ts,
            "trade_count": trade_count,
            "price_volume": price_volume,
            "quote_volume": quote_volume,
            "taker_buy_base": taker_buy_base,
            "taker_buy_quote": taker_buy_quote,
            "vwap": quote_volume / (price_volume + EPS),
            "price_open": price_open,
            "price_high": price_high,
            "price_low": price_low,
            "price_close": price_close,
            "price_std": price_std,
            "qty_mean": qty_mean,
            "qty_std": qty_std,
            "qty_p90": qty_p90,
            "qty_p99": qty_p99,
            "max_qty": max_qty,
            "sell_qty": sell_qty,
            "taker_imbalance": (taker_buy_base - sell_qty) / (price_volume + EPS),
            "early_buy_qty": early_buy_qty,
            "early_sell_qty": early_sell_qty,
            "late_buy_qty": late_buy_qty,
            "late_sell_qty": late_sell_qty,
            "large_trade_ratio": large_sum / (price_volume + EPS),
            "first_event_ts": first_event_ts,
            "last_event_ts": last_event_ts,
            "event_span_ms": np.clip(last_event_ts - first_event_ts, 0, None),
            "has_trade": 1,
        }
    )

    out = grid.merge(base, on="timestamp", how="left")
    out = _attach_empty_aggtrade_columns(out)
    out["trade_count"] = pd.to_numeric(out["trade_count"], errors="coerce").fillna(0).astype(np.int64)
    out["first_event_ts"] = pd.to_numeric(out["first_event_ts"], errors="coerce").fillna(0).astype(np.int64)
    out["last_event_ts"] = pd.to_numeric(out["last_event_ts"], errors="coerce").fillna(0).astype(np.int64)
    out["event_span_ms"] = pd.to_numeric(out["event_span_ms"], errors="coerce").fillna(0).astype(np.int64)
    out["has_trade"] = pd.to_numeric(out["has_trade"], errors="coerce").fillna(0).astype(np.int8)
    return _cast_common(out)


def _aggtrade_day_job(job: Dict[str, Any]) -> Dict[str, Any]:
    """Parses a single daily aggTrade file and writes all timeframe parquet files.

    Runs in a ProcessPoolExecutor worker; the result dict is kept pickle-friendly.
    """
    input_path = Path(job["input_path"])
    symbol = str(job["symbol"])
    timeframes_ms: Dict[str, int] = {str(k): int(v) for k, v in dict(job["timeframes_ms"]).items()}
    out_dirs: Dict[str, str] = {str(k): str(v) for k, v in dict(job["out_dirs"]).items()}
    date_token = _extract_date_token(input_path.name)

    t0 = time.perf_counter()
    try:
        work, rows_in, _src_symbol, day_start_ms = _prepare_aggtrade_work(input_path=input_path)
        rows_out_total = 0
        for tf, tf_ms in timeframes_ms.items():
            out_df = _aggregate_prepared_aggtrade(
                work=work,
                symbol=symbol,
                day_start_ms=day_start_ms,
                timeframe_ms=tf_ms,
            )
            out_name = f"{symbol}-aggtrade-{tf}-{date_token}.parquet"
            _write_parquet_atomic(out_df, Path(out_dirs[tf]) / out_name)
            rows_out_total += int(len(out_df))
        return {
            "ok": True,
            "file": input_path.name,
            "rows_in": int(rows_in),
            "rows_out": int(rows_out_total),
            "sec": time.perf_counter() - t0,
        }
    except Exception as exc:
        return {
            "ok": False,
            "file": input_path.name,
            "rows_in": 0,
            "rows_out": 0,
            "sec": time.perf_counter() - t0,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Metrics aggregation
# ---------------------------------------------------------------------------


def _prepare_metrics_work(*, input_path: Path) -> Tuple[pd.DataFrame, int, str, int]:
    source_symbol = _symbol_from_file_name(input_path.name)
    day_start_ms = _day_start_ms_from_file_name(input_path.name)

    sample_cols = _read_csv_header(input_path)
    ts_col = _pick_column(sample_cols, ["event_time", "create_time", "E", "T", "timestamp", "time"])
    symbol_col = _pick_column(sample_cols, ["symbol", "s"])
    oi_col = _pick_column(sample_cols, ["sum_open_interest"])
    oi_value_col = _pick_column(sample_cols, ["sum_open_interest_value"])
    top_trader_col = _pick_column(sample_cols, ["count_toptrader_long_short_ratio"])
    top_trader_sum_col = _pick_column(sample_cols, ["sum_toptrader_long_short_ratio"])
    global_col = _pick_column(sample_cols, ["count_long_short_ratio"])
    taker_col = _pick_column(sample_cols, ["sum_taker_long_short_vol_ratio"])

    required = [ts_col, oi_col, oi_value_col, top_trader_col, top_trader_sum_col, global_col, taker_col]
    if any(col is None for col in required):
        raise ValueError(f"metrics CSV is missing required columns. file={input_path.name}, cols={sample_cols}")

    read_cols = [
        col
        for col in [ts_col, symbol_col, oi_col, oi_value_col, top_trader_col, top_trader_sum_col, global_col, taker_col]
        if col is not None
    ]
    raw = _read_csv_frame(input_path, read_cols)
    rows_in = int(len(raw))
    if raw.empty:
        return pd.DataFrame(), rows_in, source_symbol, day_start_ms

    work = pd.DataFrame(
        {
            "ts_ms": _parse_time_series_to_ms(raw[ts_col]),
            "sum_open_interest": pd.to_numeric(raw[oi_col], errors="coerce"),
            "sum_open_interest_value": pd.to_numeric(raw[oi_value_col], errors="coerce"),
            "count_toptrader_long_short_ratio": pd.to_numeric(raw[top_trader_col], errors="coerce"),
            "sum_toptrader_long_short_ratio": pd.to_numeric(raw[top_trader_sum_col], errors="coerce"),
            "count_long_short_ratio": pd.to_numeric(raw[global_col], errors="coerce"),
            "sum_taker_long_short_vol_ratio": pd.to_numeric(raw[taker_col], errors="coerce"),
        }
    )
    if symbol_col is not None:
        work["symbol"] = raw[symbol_col].astype(str).str.upper().str.strip()
    else:
        work["symbol"] = source_symbol

    work = work[work["ts_ms"].notna()].copy()
    work["ts_ms"] = pd.to_numeric(work["ts_ms"], errors="coerce").fillna(0).astype(np.int64)
    work = work[work["ts_ms"] > 0].copy()
    return work, rows_in, source_symbol, day_start_ms


def _day_start_ms_from_date(day_dt: date) -> int:
    dt = datetime(day_dt.year, day_dt.month, day_dt.day, tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _format_event_time_utc(ts_ms: pd.Series) -> pd.Series:
    return pd.to_datetime(ts_ms, unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M:%S")


def _expected_rows_for_timeframe_ms(timeframe_ms: int) -> int:
    if timeframe_ms <= 0 or DAY_MS % int(timeframe_ms) != 0:
        raise ValueError(f"metrics timeframe must divide a day evenly: {timeframe_ms}")
    return int(DAY_MS // int(timeframe_ms))


def _validate_metrics_day_frame(
    *,
    frame: pd.DataFrame,
    day_start_ms: int,
    timeframe_ms: int,
    label: str,
):
    expected_rows = _expected_rows_for_timeframe_ms(timeframe_ms)
    if len(frame) != expected_rows:
        raise ValueError(f"{label} has an invalid row count: expected={expected_rows}, actual={len(frame)}")
    if frame.empty:
        raise ValueError(f"{label} is empty")
    ts = pd.to_numeric(frame["ts_ms"], errors="coerce").astype(np.int64)
    expected_first = int(day_start_ms)
    expected_last = int(day_start_ms + DAY_MS - int(timeframe_ms))
    if int(ts.iloc[0]) != expected_first or int(ts.iloc[-1]) != expected_last:
        raise ValueError(
            f"{label} has an invalid time range: first={int(ts.iloc[0])}, last={int(ts.iloc[-1])}, "
            f"expected_first={expected_first}, expected_last={expected_last}"
        )
    diffs = ts.diff().dropna()
    if not diffs.empty and int((diffs != int(timeframe_ms)).sum()) != 0:
        raise ValueError(f"{label} has an invalid timeframe step")
    if int(ts.duplicated().sum()) != 0:
        raise ValueError(f"{label} duplicate timestamp var")


def _build_metrics_5m_close_frame(
    *,
    raw_work: pd.DataFrame,
    symbol: str,
    start_dt: date,
    end_dt: date,
) -> Tuple[pd.DataFrame, int, int]:
    if raw_work.empty:
        raise ValueError("metrics raw frame is empty")

    start_ms = _day_start_ms_from_date(start_dt)
    end_ms = _day_start_ms_from_date(end_dt) + DAY_MS - METRICS_BASE_TIMEFRAME_MS
    grid = pd.DataFrame(
        {
            "ts_ms": np.arange(
                int(start_ms),
                int(end_ms) + METRICS_BASE_TIMEFRAME_MS,
                METRICS_BASE_TIMEFRAME_MS,
                dtype=np.int64,
            )
        }
    )

    work = raw_work.copy()
    work["ts_ms"] = pd.to_numeric(work["ts_ms"], errors="coerce").astype(np.int64)
    # Metrics create_time is treated as close-time. Minor exchange-side second
    # drift such as 00:00:01 is normalized to the 5m close label.
    work["ts_ms"] = (work["ts_ms"] // METRICS_BASE_TIMEFRAME_MS) * METRICS_BASE_TIMEFRAME_MS
    work = work[(work["ts_ms"] >= int(start_ms)) & (work["ts_ms"] <= int(end_ms))].copy()
    if work.empty:
        raise ValueError("metrics raw frame is empty in the date range")

    work["symbol"] = work["symbol"].astype(str).str.upper().str.strip()
    empty_symbol = work["symbol"] == ""
    if bool(empty_symbol.any()):
        work.loc[empty_symbol, "symbol"] = str(symbol).upper().strip()
    for col in METRICS_VALUE_COLUMNS:
        work[col] = pd.to_numeric(work[col], errors="coerce")
    work = work.sort_values(["ts_ms"], kind="mergesort").drop_duplicates(subset=["ts_ms"], keep="last")

    merged = grid.merge(work[["ts_ms", "symbol", *METRICS_VALUE_COLUMNS]], on="ts_ms", how="left")
    merged["symbol"] = merged["symbol"].ffill().bfill().fillna(str(symbol).upper().strip())
    for col in METRICS_VALUE_COLUMNS:
        merged[col] = pd.to_numeric(merged[col], errors="coerce")
    merged.loc[:, METRICS_VALUE_COLUMNS] = merged.loc[:, METRICS_VALUE_COLUMNS].ffill().bfill()
    if merged.loc[:, METRICS_VALUE_COLUMNS].isna().any().any():
        raise ValueError("Empty numeric values remained after filling the metrics 5m grid")

    merged["event_time"] = _format_event_time_utc(merged["ts_ms"])
    merged = merged.loc[:, ["ts_ms", *METRICS_OUTPUT_COLUMNS]]
    merged, _carry, repair_rows, repair_cells = _repair_metrics_frame(frame=merged, carry_by_symbol={})
    merged["ts_ms"] = pd.to_numeric(merged["ts_ms"], errors="coerce").astype(np.int64)
    merged = merged.sort_values("ts_ms", kind="mergesort").reset_index(drop=True)
    return merged, int(repair_rows), int(repair_cells)


def _derive_metrics_from_5m(*, metrics_5m: pd.DataFrame, timeframe_ms: int) -> pd.DataFrame:
    timeframe_ms = int(timeframe_ms)
    if timeframe_ms < METRICS_BASE_TIMEFRAME_MS or timeframe_ms % METRICS_BASE_TIMEFRAME_MS != 0:
        raise ValueError("metrics timeframe must be 5m or a multiple of 5m")
    if timeframe_ms == METRICS_BASE_TIMEFRAME_MS:
        return metrics_5m.copy()
    out = metrics_5m[(metrics_5m["ts_ms"] % timeframe_ms) == 0].copy()
    return out.sort_values("ts_ms", kind="mergesort").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Source processing
# ---------------------------------------------------------------------------


def _resolve_out_dirs(*, symbol: str, source: str, timeframes: List[str]) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for tf in timeframes:
        out_dir = normalized_parquet_source_dir(
            repo_root=_repo_root(),
            symbol=symbol,
            source=source,
            timeframe=tf,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        out[tf] = out_dir
    return out


def _process_aggtrade_source(
    *,
    symbol: str,
    timeframes: List[str],
    timeframes_ms: Dict[str, int],
    input_files: List[Path],
    out_dirs: Dict[str, Path],
    workers: int,
) -> RunStats:
    stats = RunStats(source="aggtrade", files_total=len(input_files))
    jobs = [
        {
            "input_path": str(path),
            "symbol": symbol,
            "timeframes_ms": dict(timeframes_ms),
            "out_dirs": {tf: str(out_dirs[tf]) for tf in timeframes},
        }
        for path in input_files
    ]

    retry_jobs: List[Dict[str, Any]] = []

    def _consume(result: Dict[str, Any], idx: int, total: int, *, job: Optional[Dict[str, Any]] = None):
        if result.get("ok"):
            stats.files_processed += 1
            stats.rows_in += int(result.get("rows_in", 0))
            stats.rows_out += int(result.get("rows_out", 0))
            print(
                f"[OK] ({idx}/{total}) {result['file']} -> {len(timeframes)} timeframe, "
                f"rows_in={result['rows_in']}, rows_out={result['rows_out']}, sec={result['sec']:.3f}"
            )
        elif job is not None:
            # Parallel pass error (mostly RAM pressure): queued for a sequential
            # retry, not counted as failed.
            retry_jobs.append(job)
            print(
                f"[ERR] ({idx}/{total}) file={result.get('file')}, reason={result.get('error')} "
                "(will be retried sequentially)"
            )
        else:
            stats.files_failed += 1
            print(f"[ERR] ({idx}/{total}) file={result.get('file')}, reason={result.get('error')}")

    if workers <= 1 or len(jobs) <= 1:
        for idx, job in enumerate(jobs, start=1):
            _consume(_aggtrade_day_job(job), idx, len(jobs))
        return stats

    completed = 0
    with ProcessPoolExecutor(max_workers=int(workers)) as pool:
        futures = {pool.submit(_aggtrade_day_job, job): job for job in jobs}
        for future in as_completed(futures):
            completed += 1
            job = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {"ok": False, "file": Path(job["input_path"]).name, "error": str(exc)}
            _consume(result, completed, len(jobs), job=job)

    if retry_jobs:
        # Once the RAM pressure is gone, retry one by one (in the main process, without parallelism).
        retry_jobs.sort(key=lambda j: str(j["input_path"]))
        print(
            f"[INFO] {len(retry_jobs)} day(s) failed in the parallel pass; "
            "starting sequential retry (workers=1)"
        )
        for idx, job in enumerate(retry_jobs, start=1):
            _consume(_aggtrade_day_job(job), idx, len(retry_jobs))
    return stats


def _process_metrics_source(
    *,
    symbol: str,
    timeframes: List[str],
    timeframes_ms: Dict[str, int],
    input_files: List[Path],
    out_dirs: Dict[str, Path],
    start_dt: date,
    end_dt: date,
) -> RunStats:
    stats = RunStats(source="metrics", files_total=len(input_files))
    started = time.perf_counter()
    try:
        raw_frames: List[pd.DataFrame] = []
        rows_in_total = 0
        for in_path in input_files:
            work, rows_in, _src_symbol, _day_start = _prepare_metrics_work(input_path=in_path)
            rows_in_total += int(rows_in)
            if not work.empty:
                raw_frames.append(work)
        if not raw_frames:
            raise ValueError("No valid raw rows found for metrics")

        raw_work = pd.concat(raw_frames, axis=0, ignore_index=True)
        metrics_5m, repair_rows_total, repair_cells_total = _build_metrics_5m_close_frame(
            raw_work=raw_work,
            symbol=symbol,
            start_dt=start_dt,
            end_dt=end_dt,
        )

        day_tokens = _iter_date_tokens(start_dt, end_dt)
        rows_out_total = 0
        for tf in timeframes:
            tf_ms = int(timeframes_ms[tf])
            tf_frame = _derive_metrics_from_5m(metrics_5m=metrics_5m, timeframe_ms=tf_ms)
            for day in day_tokens:
                day_dt = datetime.strptime(day, "%Y-%m-%d").date()
                day_start_ms = _day_start_ms_from_date(day_dt)
                day_end_ms = day_start_ms + DAY_MS
                out_df = tf_frame[(tf_frame["ts_ms"] >= day_start_ms) & (tf_frame["ts_ms"] < day_end_ms)].copy()
                out_df = out_df.sort_values("ts_ms", kind="mergesort").reset_index(drop=True)
                _validate_metrics_day_frame(
                    frame=out_df,
                    day_start_ms=day_start_ms,
                    timeframe_ms=tf_ms,
                    label=f"{symbol}-metrics-{tf}-{day}",
                )
                out_name = f"{symbol}-metrics-{tf}-{day}.parquet"
                _write_parquet_atomic(out_df.loc[:, METRICS_OUTPUT_COLUMNS], out_dirs[tf] / out_name)
                rows_out_total += int(len(out_df))

        stats.files_processed = len(input_files)
        stats.rows_in = int(rows_in_total)
        stats.rows_out = int(rows_out_total)
        sec = time.perf_counter() - started
        print(
            f"[OK] metrics close-time build -> {len(timeframes)} timeframe, "
            f"raw_files={len(input_files)}, output_days={len(day_tokens)}, "
            f"rows_in={rows_in_total}, rows_out={rows_out_total}, sec={sec:.3f}, "
            f"repair_rows={repair_rows_total}, repair_cells={repair_cells_total}"
        )
    except Exception as exc:
        stats.files_failed = max(1, len(input_files))
        print(f"[ERR] metrics close-time build failed, reason={exc}")

    print(
        f"[INFO] Metrics repair summary - changed_rows={repair_rows_total if stats.files_failed == 0 else 0}, "
        f"changed_cells={repair_cells_total if stats.files_failed == 0 else 0}"
    )
    return stats


def _process_source(
    *,
    source: str,
    timeframes: List[str],
    timeframes_ms: Dict[str, int],
    symbol: str,
    start_dt: date,
    end_dt: date,
    workers: int,
) -> RunStats:
    source_key = str(source).strip().lower()
    if source_key not in {"aggtrade", "metrics"}:
        raise ValueError(f"Unsupported source: {source}")

    symbol_upper = str(symbol).upper().strip()
    in_dir = raw_csv_source_dir(
        repo_root=_repo_root(),
        symbol=symbol_upper,
        source=source_key,
    )
    if not in_dir.exists() or not in_dir.is_dir():
        raise ValueError(f"Input folder not found: {in_dir}")

    out_dirs = _resolve_out_dirs(symbol=symbol_upper, source=source_key, timeframes=timeframes)

    if source_key == "aggtrade":
        stem_pattern = f"{symbol_upper}-aggTrades-*"
    else:
        stem_pattern = f"{symbol_upper}-metrics-*"

    discovery_start_dt = start_dt - timedelta(days=1) if source_key == "metrics" else start_dt
    input_files = _discover_day_files(
        in_dir=in_dir,
        stem_pattern=stem_pattern,
        start_dt=discovery_start_dt,
        end_dt=end_dt,
    )
    if source_key == "metrics":
        requested_days = set(_iter_date_tokens(start_dt, end_dt))
        discovered_days = {_extract_date_token(path.name) for path in input_files}
        missing_days = sorted(requested_days - discovered_days)
        if missing_days:
            raise ValueError(f"Missing metrics raw daily files: {missing_days[:10]}")

    started = time.perf_counter()
    print(
        f"[INFO] Source started - source={source_key}, symbol={symbol_upper}, "
        f"input={in_dir}, timeframes={timeframes}, files={len(input_files)}, "
        f"range={start_dt}..{end_dt}, workers={workers if source_key == 'aggtrade' else 1}"
    )

    if source_key == "aggtrade":
        stats = _process_aggtrade_source(
            symbol=symbol_upper,
            timeframes=timeframes,
            timeframes_ms=timeframes_ms,
            input_files=input_files,
            out_dirs=out_dirs,
            workers=workers,
        )
    else:
        stats = _process_metrics_source(
            symbol=symbol_upper,
            timeframes=timeframes,
            timeframes_ms=timeframes_ms,
            input_files=input_files,
            out_dirs=out_dirs,
            start_dt=start_dt,
            end_dt=end_dt,
        )

    elapsed = time.perf_counter() - started
    print(
        f"[INFO] Source completed - source={source_key}, processed={stats.files_processed}, "
        f"skipped={stats.files_skipped}, failed={stats.files_failed}, "
        f"rows_in={stats.rows_in}, rows_out={stats.rows_out}, sec={elapsed:.3f}"
    )
    return stats


def _default_workers() -> int:
    cpu = os.cpu_count() or 4
    return max(1, min(4, cpu - 1))


def run_source_buckets(
    *,
    source: str,
    timeframes: Any = None,
    symbol: str,
    start_date: str,
    end_date: str,
    use_existing_csv: bool = False,
    concurrency: int = 8,
    timeout_sec: int = 300,
    workers: Optional[int] = None,
) -> int:
    tf_list = _normalize_timeframes(timeframes if timeframes else DEFAULT_TIMEFRAMES)
    timeframes_ms = {tf: _parse_timeframe_to_ms(tf) for tf in tf_list}
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise ValueError("symbol must not be empty")
    source_key = str(source).strip().lower()
    if source_key not in {"all", "aggtrade", "metrics"}:
        raise ValueError(f"Invalid source: {source}. Expected: all, aggtrade, metrics")
    sources = ["aggtrade", "metrics"] if source_key == "all" else [source_key]
    use_existing_csv = bool(use_existing_csv)
    worker_count = int(workers) if workers else _default_workers()

    start_dt = _parse_date(str(start_date))
    end_dt = _parse_date(str(end_date))
    if start_dt > end_dt:
        raise ValueError("start-date must not be later than end-date")
    day_tokens = _iter_date_tokens(start_dt, end_dt)

    global_started = time.perf_counter()
    print(
        f"[INFO] Precompute starting - sources={sources}, timeframes={tf_list}, symbol={symbol}, "
        f"use_existing_csv={use_existing_csv}, workers={worker_count}, "
        f"csv_root={_csv_root()}, parquet_root={_parquet_root()}"
    )
    if pacsv is None:
        print("[WARN] pyarrow.csv not found, the pandas parser will be used (slower).")

    all_stats: List[RunStats] = []
    for source_name in sources:
        _maybe_download_source_zips(
            source=source_name,
            symbol=symbol,
            day_tokens=day_tokens,
            use_existing_csv=use_existing_csv,
            concurrency=int(concurrency),
            timeout_sec=int(timeout_sec),
        )
        stats = _process_source(
            source=source_name,
            timeframes=tf_list,
            timeframes_ms=timeframes_ms,
            symbol=symbol,
            start_dt=start_dt,
            end_dt=end_dt,
            workers=worker_count,
        )
        all_stats.append(stats)

    total = RunStats(source="all")
    total.files_total = sum(s.files_total for s in all_stats)
    total.files_processed = sum(s.files_processed for s in all_stats)
    total.files_skipped = sum(s.files_skipped for s in all_stats)
    total.files_failed = sum(s.files_failed for s in all_stats)
    total.rows_in = sum(s.rows_in for s in all_stats)
    total.rows_out = sum(s.rows_out for s in all_stats)
    elapsed = time.perf_counter() - global_started
    print(
        f"[INFO] All sources completed - files_total={total.files_total}, "
        f"processed={total.files_processed}, skipped={total.files_skipped}, failed={total.files_failed}, "
        f"rows_in={total.rows_in}, rows_out={total.rows_out}, sec={elapsed:.3f}"
    )
    return 0 if total.files_failed == 0 else 2
