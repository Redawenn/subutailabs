from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.source_precompute.build_markprice_dataset import run_markprice_dataset
from tools.source_precompute.build_source_buckets import run_source_buckets
from tools.source_precompute.build_klines_dataset import run_klines_dataset


DEFAULT_TIMEFRAMES = "5m,15m,30m,1h,4h"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Source precompute orchestrator. Runs the markprice dataset and "
            "aggtrade/metrics bucket precompute pipelines from a single entry point. "
            "All timeframes are produced in a single pass."
        )
    )
    parser.add_argument(
        "--pipeline",
        type=str,
        default="all",
        choices=["all", "markprice", "buckets", "klines"],
        help="Pipeline to run. all => markprice + buckets + klines",
    )
    parser.add_argument(
        "--source",
        type=str,
        default="all",
        choices=["all", "aggtrade", "metrics"],
        help="Source selection for the buckets pipeline",
    )
    parser.add_argument("--symbol", type=str, default="BTCUSDT", help="Example: BTCUSDT")
    parser.add_argument(
        "--timeframes",
        type=str,
        default=DEFAULT_TIMEFRAMES,
        help=(
            "Comma-separated list of timeframes. Default full set: "
            f"{DEFAULT_TIMEFRAMES}. Each daily file is parsed once and all "
            "timeframes are produced in the same pass."
        ),
    )
    parser.add_argument(
        "--timeframe",
        type=str,
        default=None,
        help="(Legacy argument) A single timeframe. If given, it replaces --timeframes.",
    )
    parser.add_argument("--start-date", type=str, required=True, help="DD.MM.YYYY or YYYY-MM-DD")
    parser.add_argument("--end-date", type=str, required=True, help="DD.MM.YYYY or YYYY-MM-DD")
    parser.add_argument(
        "--klines-timeframe",
        type=str,
        default="1m",
        help="Klines pipeline timeframe (broker replay data). Default: 1m",
    )
    parser.add_argument(
        "--use-existing-csv",
        action="store_true",
        help="Skip the download step and use the existing ZIP/CSV files",
    )
    parser.add_argument("--concurrency", type=int, default=8, help="Number of concurrent ZIP downloads")
    parser.add_argument("--timeout-sec", type=int, default=300, help="HTTP timeout for ZIP downloads")
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help=(
            "Number of parallel workers for aggTrade day processing. Default: min(4, cpu-1). "
            "Each worker processes one daily file in memory; lower it if RAM is limited."
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    pipeline = str(args.pipeline).strip().lower()
    timeframes = str(args.timeframe).strip() if args.timeframe else str(args.timeframes).strip()

    overall_code = 0

    if pipeline in {"all", "markprice"}:
        print("[INFO] Orchestrator -> markprice pipeline starting")
        code = run_markprice_dataset(
            symbol=str(args.symbol),
            timeframes=timeframes,
            start_date=str(args.start_date),
            end_date=str(args.end_date),
            use_existing_csv=bool(args.use_existing_csv),
            concurrency=int(args.concurrency),
            timeout_sec=int(args.timeout_sec),
        )
        if code != 0 and overall_code == 0:
            overall_code = int(code)

    if pipeline in {"all", "buckets"}:
        print("[INFO] Orchestrator -> buckets pipeline starting")
        code = run_source_buckets(
            source=str(args.source),
            timeframes=timeframes,
            symbol=str(args.symbol),
            start_date=str(args.start_date),
            end_date=str(args.end_date),
            use_existing_csv=bool(args.use_existing_csv),
            concurrency=int(args.concurrency),
            timeout_sec=int(args.timeout_sec),
            workers=args.workers,
        )
        if code != 0 and overall_code == 0:
            overall_code = int(code)

    if pipeline in {"all", "klines"}:
        print("[INFO] Orchestrator -> klines pipeline starting")
        code = run_klines_dataset(
            symbol=str(args.symbol),
            start_date=str(args.start_date),
            end_date=str(args.end_date),
            timeframe=str(args.klines_timeframe),
            use_existing_csv=bool(args.use_existing_csv),
            concurrency=int(args.concurrency),
            timeout_sec=int(args.timeout_sec),
        )
        if code != 0 and overall_code == 0:
            overall_code = int(code)

    return int(overall_code)


if __name__ == "__main__":
    raise SystemExit(main())
