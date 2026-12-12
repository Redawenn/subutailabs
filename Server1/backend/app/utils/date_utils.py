import re
from datetime import datetime

from fastapi import HTTPException, status


DATE_PATTERN = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")


def parse_ddmmyyyy_or_422(value: str, field_name: str) -> datetime:
    raw = str(value or "").strip()
    if not DATE_PATTERN.fullmatch(raw):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field_name} must be in DD.MM.YYYY format",
        )
    try:
        return datetime.strptime(raw, "%d.%m.%Y")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field_name} is not a valid date",
        ) from exc


def validate_non_overlapping_windows_or_422(
    train_start: str,
    train_end: str,
    backtest_start: str,
    backtest_end: str,
) -> None:
    train_start_dt = parse_ddmmyyyy_or_422(train_start, "train_start_date")
    train_end_dt = parse_ddmmyyyy_or_422(train_end, "train_end_date")
    backtest_start_dt = parse_ddmmyyyy_or_422(backtest_start, "backtest_start_date")
    backtest_end_dt = parse_ddmmyyyy_or_422(backtest_end, "backtest_end_date")

    if not (train_start_dt < train_end_dt):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="train_start_date must be earlier than train_end_date",
        )
    if not (backtest_start_dt < backtest_end_dt):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="backtest_start_date must be earlier than backtest_end_date",
        )

    latest_start = max(train_start_dt, backtest_start_dt)
    earliest_end = min(train_end_dt, backtest_end_dt)
    if latest_start <= earliest_end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Train and backtest date ranges must not overlap or share a boundary date"
            ),
        )

