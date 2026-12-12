from __future__ import annotations

import asyncio
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import numpy as np
import pandas as pd

from tools.source_precompute.market_data_paths import (
    normalized_parquet_source_dir,
    raw_csv_exchange_root,
    raw_csv_source_dir,
)


DAY_MS = 24 * 60 * 60 * 1000
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TF_RE = re.compile(r"^(\d+)\s*([mhdw])$", re.IGNORECASE)

DEFAULT_TIMEFRAMES: List[str] = ["5m", "15m", "30m", "1h", "4h"]

MARKPRICE_COLUMNS = ["open_time", "close_time", "close"]
FUNDING_COLUMNS = ["calc_time", "last_funding_rate"]


@dataclass
class DownloadStats:
    requested: int = 0
    downloaded: int = 0
    skipped_existing: int = 0
    failed: int = 0


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _parse_date(raw: str) -> date:
    text = str(raw).strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Invalid date format: {raw}. Expected: DD.MM.YYYY or YYYY-MM-DD")


def _normalize_timeframes(raw: Any) -> List[str]:
    if raw is None:
        return list(DEFAULT_TIMEFRAMES)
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


def _parse_timeframe_to_ms(raw: str) -> int:
    text = str(raw).strip().lower()
    match = TF_RE.fullmatch(text)
    if match is None:
        raise ValueError(f"Invalid timeframe: {raw}. Examples: 1m, 5m, 15m, 1h, 4h, 1d")
    value = int(match.group(1))
    unit = str(match.group(2)).lower()
    if value <= 0:
        raise ValueError("timeframe must be positive")

    if unit == "m":
        ms = value * 60_000
    elif unit == "h":
        ms = value * 60 * 60_000
    elif unit == "d":
        ms = value * DAY_MS
    elif unit == "w":
        ms = value * 7 * DAY_MS
    else:
        raise ValueError(f"Unsupported timeframe unit: {unit}")

    if DAY_MS % ms != 0:
        raise ValueError("timeframe must divide a day evenly (e.g. 1m, 5m, 15m, 30m, 1h, 4h, 1d)")
    return int(ms)


def _iter_dates(start_dt: date, end_dt: date) -> List[str]:
    out: List[str] = []
    cursor = start_dt
    while cursor <= end_dt:
        out.append(cursor.strftime("%Y-%m-%d"))
        cursor += timedelta(days=1)
    return out


def _iter_month_tokens(start_dt: date, end_dt: date) -> List[str]:
    out: List[str] = []
    cursor = date(start_dt.year, start_dt.month, 1)
    end_month = date(end_dt.year, end_dt.month, 1)
    while cursor <= end_month:
        out.append(cursor.strftime("%Y-%m"))
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)
    return out


def _build_markprice_url(*, symbol: str, timeframe: str, day_token: str) -> str:
    sym = str(symbol).upper().strip()
    tf = str(timeframe).strip()
    return (
        f"https://data.binance.vision/data/futures/um/daily/markPriceKlines/"
        f"{sym}/{tf}/{sym}-{tf}-{day_token}.zip"
    )


def _build_indexprice_url(*, symbol: str, timeframe: str, day_token: str) -> str:
    sym = str(symbol).upper().strip()
    tf = str(timeframe).strip()
    return (
        f"https://data.binance.vision/data/futures/um/daily/indexPriceKlines/"
        f"{sym}/{tf}/{sym}-{tf}-{day_token}.zip"
    )


def _build_funding_url(*, symbol: str, month_token: str) -> str:
    sym = str(symbol).upper().strip()
    return (
        f"https://data.binance.vision/data/futures/um/monthly/fundingRate/"
        f"{sym}/{sym}-fundingRate-{month_token}.zip"
    )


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


def _resolve_day_file(*, csv_dir: Path, stem: str) -> Optional[Path]:
    """Returns the already extracted CSV for the same day if present, otherwise the ZIP."""
    csv_path = csv_dir / f"{stem}.csv"
    if csv_path.exists():
        return csv_path
    zip_path = csv_dir / f"{stem}.zip"
    if zip_path.exists():
        return zip_path
    return None


def _read_table(path: Path) -> pd.DataFrame:
    # pandas reads ZIPs containing a single CSV directly; no extraction needed.
    return pd.read_csv(path, compression="infer")


def _load_price_frame(*, path: Path, step_ms: int) -> pd.DataFrame:
    raw = _read_table(path)
    missing = [c for c in MARKPRICE_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"{path.name} is missing columns: {missing}")

    open_time = pd.to_numeric(raw["open_time"], errors="coerce")
    close_px = pd.to_numeric(raw["close"], errors="coerce")
    valid = open_time.notna() & close_px.notna() & np.isfinite(close_px) & (close_px > 0.0)
    if not valid.any():
        raise ValueError(f"{path.name} contains no valid price rows")

    out = pd.DataFrame(
        {
            "E": open_time[valid].astype(np.int64),
            "close": close_px[valid].astype(np.float64),
        }
    )
    out = out.sort_values("E", kind="mergesort").drop_duplicates(subset=["E"], keep="last").reset_index(drop=True)
    if out.empty:
        raise ValueError(f"{path.name} is empty after normalization")

    diffs = out["E"].diff().dropna()
    if not diffs.empty:
        bad = int((diffs != int(step_ms)).sum())
        if bad:
            raise ValueError(f"{path.name} has an invalid timeframe step. expected={step_ms}ms, bad_diffs={bad}")
    return out


def _load_funding_events(*, csv_dir: Path, symbol: str) -> pd.DataFrame:
    sym = str(symbol).upper().strip()
    by_month: Dict[str, Path] = {}
    for suffix in (".zip", ".csv"):
        for path in sorted(csv_dir.glob(f"{sym}-fundingRate-*{suffix}")):
            stem = path.stem
            if stem in by_month and by_month[stem].suffix.lower() == ".csv":
                continue
            by_month[stem] = path
    files = [by_month[key] for key in sorted(by_month.keys())]
    if not files:
        raise ValueError(f"Funding file not found: {csv_dir} (symbol={sym})")

    frames: List[pd.DataFrame] = []
    for path in files:
        raw = _read_table(path)
        missing = [c for c in FUNDING_COLUMNS if c not in raw.columns]
        if missing:
            raise ValueError(f"{path.name} is missing funding columns: {missing}")

        ts = pd.to_numeric(raw["calc_time"], errors="coerce")
        fr = pd.to_numeric(raw["last_funding_rate"], errors="coerce")
        valid = ts.notna() & fr.notna() & np.isfinite(fr)
        if not valid.any():
            continue
        frames.append(
            pd.DataFrame(
                {
                    "calc_time": ts[valid].astype(np.int64),
                    "last_funding_rate": fr[valid].astype(np.float64),
                }
            )
        )

    if not frames:
        raise ValueError("No valid rows came out of the funding files")

    out = pd.concat(frames, axis=0, ignore_index=True)
    out = out.sort_values("calc_time", kind="mergesort").drop_duplicates(subset=["calc_time"], keep="last")
    out = out.reset_index(drop=True)
    return out


def _validate_required_inputs(
    *,
    csv_mark_dir: Path,
    csv_index_dir: Path,
    csv_funding_dir: Path,
    symbol: str,
    timeframe: str,
    days: List[str],
    months: List[str],
):
    missing_mark = [
        f"{symbol}-{timeframe}-{day}"
        for day in days
        if _resolve_day_file(csv_dir=csv_mark_dir, stem=f"{symbol}-{timeframe}-{day}") is None
    ]
    missing_index = [
        f"{symbol}-{timeframe}-{day}"
        for day in days
        if _resolve_day_file(csv_dir=csv_index_dir, stem=f"{symbol}-{timeframe}-{day}") is None
    ]
    missing_funding = [
        f"{symbol}-fundingRate-{month}"
        for month in months
        if _resolve_day_file(csv_dir=csv_funding_dir, stem=f"{symbol}-fundingRate-{month}") is None
    ]

    def _short_preview(items: List[str]) -> str:
        if not items:
            return ""
        preview = ", ".join(items[:5])
        if len(items) > 5:
            preview += " ..."
        return preview

    if missing_mark:
        raise FileNotFoundError(f"Missing markprice files ({len(missing_mark)}): {_short_preview(missing_mark)}")
    if missing_index:
        raise FileNotFoundError(f"Missing indexprice files ({len(missing_index)}): {_short_preview(missing_index)}")
    if missing_funding:
        raise FileNotFoundError(f"Missing fundingrate files ({len(missing_funding)}): {_short_preview(missing_funding)}")


def _build_markprice_day_frame(
    *,
    symbol: str,
    mark_df: pd.DataFrame,
    index_df: pd.DataFrame,
    funding_df: pd.DataFrame,
) -> pd.DataFrame:
    mark_work = mark_df.sort_values("E", kind="mergesort").reset_index(drop=True)
    index_work = index_df.sort_values("E", kind="mergesort").reset_index(drop=True)
    funding_work = funding_df.sort_values("calc_time", kind="mergesort").reset_index(drop=True)

    event_ts = mark_work["E"].to_numpy(dtype=np.int64, copy=False)
    mark_px = mark_work["close"].to_numpy(dtype=np.float64, copy=False)

    idx_merged = pd.merge_asof(
        pd.DataFrame({"E": event_ts}),
        index_work.rename(columns={"close": "index_close"}),
        on="E",
        direction="backward",
    )
    index_px = pd.to_numeric(idx_merged["index_close"], errors="coerce").astype(np.float64)
    if index_px.isna().any():
        raise ValueError("Empty values appeared while aligning indexprice")

    fund_merged = pd.merge_asof(
        pd.DataFrame({"E": event_ts}),
        funding_work.rename(columns={"calc_time": "funding_ts"}),
        left_on="E",
        right_on="funding_ts",
        direction="backward",
    )
    funding_rate = pd.to_numeric(fund_merged["last_funding_rate"], errors="coerce").fillna(0.0).astype(np.float64)

    premium_px = (mark_px - index_px.to_numpy(dtype=np.float64, copy=False)).astype(np.float64)

    out = pd.DataFrame(
        {
            "event_type": "markPriceUpdate",
            "timestamp": event_ts.astype(np.int64),
            "symbol": str(symbol).upper().strip(),
            "mark_price": mark_px.astype(np.float64),
            "index_price": index_px.to_numpy(dtype=np.float64, copy=False),
            "premium_price": premium_px,
            "funding_rate": funding_rate.astype(np.float64),
        }
    )
    return out.loc[
        :,
        [
            "event_type",
            "timestamp",
            "symbol",
            "mark_price",
            "index_price",
            "premium_price",
            "funding_rate",
        ],
    ]


def _validate_date_token(name: str) -> bool:
    return DATE_RE.fullmatch(str(name).strip()) is not None


def _safe_fs_token(raw: str) -> str:
    text = str(raw).strip()
    out = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    return out or "unknown"


def _build_tf_paths(*, repo_root: Path, symbol: str, timeframe: str) -> Dict[str, Path]:
    symbol_upper = str(symbol).upper().strip()
    safe_tf = _safe_fs_token(timeframe).lower()
    return {
        "csv_mark": raw_csv_source_dir(
            repo_root=repo_root,
            symbol=symbol_upper,
            source="markprice",
            timeframe=safe_tf,
        ),
        "csv_index": raw_csv_source_dir(
            repo_root=repo_root,
            symbol=symbol_upper,
            source="indexprice",
            timeframe=safe_tf,
        ),
        "output": normalized_parquet_source_dir(
            repo_root=repo_root,
            symbol=symbol_upper,
            source="markprice",
            timeframe=safe_tf,
        ),
    }


def run_markprice_dataset(
    *,
    symbol: str,
    timeframes: Any = None,
    start_date: str,
    end_date: str,
    use_existing_csv: bool = False,
    concurrency: int = 8,
    timeout_sec: int = 300,
) -> int:
    symbol = str(symbol).upper().strip()
    if not symbol:
        raise ValueError("symbol must not be empty")
    tf_list = _normalize_timeframes(timeframes)
    tf_ms_map = {tf: _parse_timeframe_to_ms(tf) for tf in tf_list}

    start_dt = _parse_date(str(start_date))
    end_dt = _parse_date(str(end_date))
    if start_dt > end_dt:
        raise ValueError("start-date must not be later than end-date")

    repo_root = _repo_root()
    csv_root = raw_csv_exchange_root(repo_root=repo_root) / symbol
    csv_root.mkdir(parents=True, exist_ok=True)
    csv_funding_dir = raw_csv_source_dir(
        repo_root=repo_root,
        symbol=symbol,
        source="fundingrate",
    )
    csv_funding_dir.mkdir(parents=True, exist_ok=True)

    tf_paths: Dict[str, Dict[str, Path]] = {}
    for tf in tf_list:
        paths = _build_tf_paths(repo_root=repo_root, symbol=symbol, timeframe=tf)
        for key in ("csv_mark", "csv_index", "output"):
            paths[key].mkdir(parents=True, exist_ok=True)
        tf_paths[tf] = paths

    days = _iter_dates(start_dt, end_dt)
    months = _iter_month_tokens(start_dt, end_dt)
    if not all(_validate_date_token(day) for day in days):
        raise ValueError("Invalid day token format")

    print(
        f"[INFO] Build starting - symbol={symbol}, timeframes={tf_list}, "
        f"start={start_dt}, end={end_dt}, days={len(days)}, months={len(months)}"
    )

    if bool(use_existing_csv):
        print("[INFO] --use-existing-csv active: download step skipped.")
    else:
        download_jobs: List[Tuple[str, Path]] = []
        for tf in tf_list:
            paths = tf_paths[tf]
            for day in days:
                stem = f"{symbol}-{tf}-{day}"
                if _resolve_day_file(csv_dir=paths["csv_mark"], stem=stem) is None:
                    download_jobs.append(
                        (
                            _build_markprice_url(symbol=symbol, timeframe=tf, day_token=day),
                            paths["csv_mark"] / f"{stem}.zip",
                        )
                    )
                if _resolve_day_file(csv_dir=paths["csv_index"], stem=stem) is None:
                    download_jobs.append(
                        (
                            _build_indexprice_url(symbol=symbol, timeframe=tf, day_token=day),
                            paths["csv_index"] / f"{stem}.zip",
                        )
                    )
        for month in months:
            stem = f"{symbol}-fundingRate-{month}"
            if _resolve_day_file(csv_dir=csv_funding_dir, stem=stem) is None:
                download_jobs.append(
                    (
                        _build_funding_url(symbol=symbol, month_token=month),
                        csv_funding_dir / f"{stem}.zip",
                    )
                )

        stats = asyncio.run(
            _download_all(
                jobs=download_jobs,
                concurrency=int(concurrency),
                timeout_sec=int(timeout_sec),
            )
        )
        print(
            f"[INFO] Download completed - requested={stats.requested}, downloaded={stats.downloaded}, "
            f"skipped_existing={stats.skipped_existing}, failed={stats.failed}"
        )
        if stats.failed > 0:
            raise RuntimeError(f"{stats.failed} error(s) occurred during the download step")

    for tf in tf_list:
        _validate_required_inputs(
            csv_mark_dir=tf_paths[tf]["csv_mark"],
            csv_index_dir=tf_paths[tf]["csv_index"],
            csv_funding_dir=csv_funding_dir,
            symbol=symbol,
            timeframe=tf,
            days=days,
            months=months,
        )

    funding_df = _load_funding_events(csv_dir=csv_funding_dir, symbol=symbol)

    total_written = 0
    for tf in tf_list:
        paths = tf_paths[tf]
        step_ms = tf_ms_map[tf]
        written = 0
        for day in days:
            stem = f"{symbol}-{tf}-{day}"
            mark_path = _resolve_day_file(csv_dir=paths["csv_mark"], stem=stem)
            index_path = _resolve_day_file(csv_dir=paths["csv_index"], stem=stem)
            if mark_path is None:
                raise FileNotFoundError(f"Markprice file not found: {paths['csv_mark'] / stem}")
            if index_path is None:
                raise FileNotFoundError(f"Indexprice file not found: {paths['csv_index'] / stem}")

            mark_df = _load_price_frame(path=mark_path, step_ms=step_ms)
            index_df = _load_price_frame(path=index_path, step_ms=step_ms)

            out_df = _build_markprice_day_frame(
                symbol=symbol,
                mark_df=mark_df,
                index_df=index_df,
                funding_df=funding_df,
            )
            out_path = paths["output"] / f"{symbol}-markprice-{tf}-{day}.parquet"
            out_df.to_parquet(out_path, index=False, engine="pyarrow", compression="snappy")
            written += 1
            if written == 1 or written % 25 == 0 or written == len(days):
                print(f"[OK] ({tf}) ({written}/{len(days)}) {out_path.name} rows={len(out_df)}")
        total_written += written
        print(f"[INFO] Timeframe completed - tf={tf}, files_written={written}, output={paths['output']}")

    print(f"[INFO] Build completed - timeframes={tf_list}, files_written={total_written}")
    return 0
