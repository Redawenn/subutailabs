import json
import uuid
from typing import List

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response, status

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import SavedDatasetCreateRequest, SavedDatasetPatchRequest, SavedDatasetResponse
from ..repositories import row_to_iso_str
from ..services.entitlements import (
    ensure_dataset_window_limits,
    ensure_entity_create_allowed,
    resolve_entitlement_context,
)
from ..utils.date_utils import parse_ddmmyyyy_or_422, validate_non_overlapping_windows_or_422
from ..utils.json_utils import parse_json_list_strict


DEFAULT_DATA_SOURCES = ["ohlcv", "aggtrade", "metrics", "markprice"]
DEFAULT_SOURCE_GROUPS = ["aggtrade", "metrics", "markprice"]
ALLOWED_PROVIDER = "Binance"
ALLOWED_MARKET_TYPE = "Crypto Futures"
ALLOWED_SYMBOLS = {"BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"}
ACTIVE_DATASET_RUN_STATES = ("created", "queued", "running", "uploading_results")
# Number of daily bars (rows) per timeframe: 1440 minutes / timeframe minutes.
ROWS_PER_DAY_BY_TIMEFRAME = {"5m": 288, "15m": 96, "30m": 48, "1h": 24, "4h": 6}
ROWS_PER_5M_DAY = ROWS_PER_DAY_BY_TIMEFRAME["5m"]

router = APIRouter(prefix="/api/v1/datasets", tags=["datasets"])


def _estimate_rows(*, timeframe: str, start_date: str, end_date: str) -> int:
    rows_per_day = ROWS_PER_DAY_BY_TIMEFRAME.get(str(timeframe).strip().lower(), ROWS_PER_5M_DAY)
    start_dt = parse_ddmmyyyy_or_422(start_date, "start_date")
    end_dt = parse_ddmmyyyy_or_422(end_date, "end_date")
    if end_dt < start_dt:
        return 0
    return int((end_dt - start_dt).days + 1) * rows_per_day


def _validate_dataset_catalog_values(*, provider: str, market_type: str, symbol: str):
    if provider != ALLOWED_PROVIDER:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"provider can only be '{ALLOWED_PROVIDER}'",
        )
    if market_type != ALLOWED_MARKET_TYPE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"market_type can only be '{ALLOWED_MARKET_TYPE}'",
        )
    if symbol not in ALLOWED_SYMBOLS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported symbol: {symbol}",
        )


def _row_to_response(row: asyncpg.Record) -> SavedDatasetResponse:
    return SavedDatasetResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        provider=str(row["provider"]),
        market_type=str(row["market_type"]),
        symbol=str(row["symbol"]),
        timeframe=str(row["timeframe"]),
        train_start_date=str(row["train_start_date"]),
        train_end_date=str(row["train_end_date"]),
        backtest_start_date=str(row["backtest_start_date"]),
        backtest_end_date=str(row["backtest_end_date"]),
        data_sources=(
            []
            if row["data_inputs_json"] is None
            else parse_json_list_strict(
                row["data_inputs_json"],
                field_name="data_inputs_json",
                subject_label="Dataset",
            )
        ),
        source_groups=(
            []
            if row["source_groups_json"] is None
            else parse_json_list_strict(
                row["source_groups_json"],
                field_name="source_groups_json",
                subject_label="Dataset",
            )
        ),
        estimated_train_rows=int(row["estimated_train_rows"] or 0),
        estimated_backtest_rows=int(row["estimated_backtest_rows"] or 0),
        status=str(row["status"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
        updated_at=row_to_iso_str(row["updated_at"]) or "",
    )


@router.get("", response_model=List[SavedDatasetResponse])
async def list_saved_datasets(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            id,
            name,
            provider,
            market_type,
            symbol,
            timeframe,
            train_start_date,
            train_end_date,
            backtest_start_date,
            backtest_end_date,
            data_inputs_json,
            source_groups_json,
            estimated_train_rows,
            estimated_backtest_rows,
            status,
            created_at,
            updated_at
        FROM saved_datasets
        WHERE user_id = $1::uuid
        ORDER BY updated_at DESC
        """,
        current_user.id,
    )
    return [_row_to_response(row) for row in rows]


@router.post("", response_model=SavedDatasetResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_dataset(
    payload: SavedDatasetCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    validate_non_overlapping_windows_or_422(
        payload.train_start_date,
        payload.train_end_date,
        payload.backtest_start_date,
        payload.backtest_end_date,
    )

    dataset_id = str(uuid.uuid4())
    provider = payload.provider.strip()
    market_type = payload.market_type.strip()
    symbol = payload.symbol.upper().strip()
    _validate_dataset_catalog_values(provider=provider, market_type=market_type, symbol=symbol)

    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_datasets",
                limit_key="max_datasets",
            )
            ensure_dataset_window_limits(
                entitlement_ctx,
                train_start=parse_ddmmyyyy_or_422(payload.train_start_date, "train_start_date"),
                train_end=parse_ddmmyyyy_or_422(payload.train_end_date, "train_end_date"),
                backtest_start=parse_ddmmyyyy_or_422(payload.backtest_start_date, "backtest_start_date"),
                backtest_end=parse_ddmmyyyy_or_422(payload.backtest_end_date, "backtest_end_date"),
            )

            try:
                row = await conn.fetchrow(
                    """
                    INSERT INTO saved_datasets (
                        id,
                        user_id,
                        name,
                        provider,
                        market_type,
                        symbol,
                        timeframe,
                        train_start_date,
                        train_end_date,
                        backtest_start_date,
                        backtest_end_date,
                        data_inputs_json,
                        source_groups_json,
                        estimated_train_rows,
                        estimated_backtest_rows,
                        status
                    )
                    VALUES (
                        $1::uuid,
                        $2::uuid,
                        $3,
                        $4,
                        $5,
                        $6,
                        $7,
                        $8,
                        $9,
                        $10,
                        $11,
                        $12::jsonb,
                        $13::jsonb,
                        $14,
                        $15,
                        $16
                    )
                    RETURNING
                        id,
                        name,
                        provider,
                        market_type,
                        symbol,
                        timeframe,
                        train_start_date,
                        train_end_date,
                        backtest_start_date,
                        backtest_end_date,
                        data_inputs_json,
                        source_groups_json,
                        estimated_train_rows,
                        estimated_backtest_rows,
                        status,
                        created_at,
                        updated_at
                    """,
                    dataset_id,
                    current_user.id,
                    payload.name.strip(),
                    provider,
                    market_type,
                    symbol,
                    payload.timeframe,
                    payload.train_start_date.strip(),
                    payload.train_end_date.strip(),
                    payload.backtest_start_date.strip(),
                    payload.backtest_end_date.strip(),
                    json.dumps(DEFAULT_DATA_SOURCES, ensure_ascii=True),
                    json.dumps(DEFAULT_SOURCE_GROUPS, ensure_ascii=True),
                    _estimate_rows(
                        timeframe=payload.timeframe,
                        start_date=payload.train_start_date,
                        end_date=payload.train_end_date,
                    ),
                    _estimate_rows(
                        timeframe=payload.timeframe,
                        start_date=payload.backtest_start_date,
                        end_date=payload.backtest_end_date,
                    ),
                    "ready",
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A dataset with the same name already exists",
                ) from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Dataset could not be saved")
    return _row_to_response(row)


@router.patch("/{dataset_id}", response_model=SavedDatasetResponse)
async def patch_saved_dataset(
    dataset_id: str,
    payload: SavedDatasetPatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT
            id,
            name,
            provider,
            market_type,
            symbol,
            timeframe,
            train_start_date,
            train_end_date,
            backtest_start_date,
            backtest_end_date,
            created_at,
            updated_at
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
          AND status = 'ready'
        """,
        dataset_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")

    train_start_date = (payload.train_start_date or str(existing["train_start_date"]))
    train_end_date = (payload.train_end_date or str(existing["train_end_date"]))
    backtest_start_date = (payload.backtest_start_date or str(existing["backtest_start_date"]))
    backtest_end_date = (payload.backtest_end_date or str(existing["backtest_end_date"]))

    validate_non_overlapping_windows_or_422(
        train_start_date,
        train_end_date,
        backtest_start_date,
        backtest_end_date,
    )

    resolved_name = payload.name.strip() if payload.name is not None else str(existing["name"])
    resolved_provider = payload.provider.strip() if payload.provider is not None else str(existing["provider"])
    resolved_market_type = (
        payload.market_type.strip() if payload.market_type is not None else str(existing["market_type"])
    )
    resolved_symbol = payload.symbol.upper().strip() if payload.symbol is not None else str(existing["symbol"])
    resolved_timeframe = payload.timeframe or str(existing["timeframe"])
    _validate_dataset_catalog_values(
        provider=resolved_provider,
        market_type=resolved_market_type,
        symbol=resolved_symbol,
    )

    entitlement_ctx = None
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
            ensure_dataset_window_limits(
                entitlement_ctx,
                train_start=parse_ddmmyyyy_or_422(train_start_date, "train_start_date"),
                train_end=parse_ddmmyyyy_or_422(train_end_date, "train_end_date"),
                backtest_start=parse_ddmmyyyy_or_422(backtest_start_date, "backtest_start_date"),
                backtest_end=parse_ddmmyyyy_or_422(backtest_end_date, "backtest_end_date"),
            )
            try:
                row = await conn.fetchrow(
            """
            UPDATE saved_datasets
            SET
                name = $3,
                provider = $4,
                market_type = $5,
                symbol = $6,
                timeframe = $7,
                train_start_date = $8,
                train_end_date = $9,
                backtest_start_date = $10,
                backtest_end_date = $11,
                data_inputs_json = $12::jsonb,
            source_groups_json = $13::jsonb,
                estimated_train_rows = $14,
                estimated_backtest_rows = $15,
                updated_at = NOW()
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            RETURNING
                id,
                name,
                provider,
                market_type,
                symbol,
                timeframe,
                train_start_date,
                train_end_date,
                backtest_start_date,
                backtest_end_date,
                data_inputs_json,
                source_groups_json,
                estimated_train_rows,
                estimated_backtest_rows,
                status,
                created_at,
                updated_at
            """,
            dataset_id,
            current_user.id,
            resolved_name,
            resolved_provider,
            resolved_market_type,
            resolved_symbol,
            resolved_timeframe,
            train_start_date,
            train_end_date,
            backtest_start_date,
            backtest_end_date,
            json.dumps(DEFAULT_DATA_SOURCES, ensure_ascii=True),
            json.dumps(DEFAULT_SOURCE_GROUPS, ensure_ascii=True),
            _estimate_rows(
                timeframe=resolved_timeframe,
                start_date=train_start_date,
                end_date=train_end_date,
            ),
            _estimate_rows(
                timeframe=resolved_timeframe,
                start_date=backtest_start_date,
                end_date=backtest_end_date,
            ),
        )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A dataset with the same name already exists",
                ) from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return _row_to_response(row)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_dataset(
    dataset_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        dataset_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")

    active_run_exists = await pool.fetchval(
        """
        SELECT 1
        FROM runs
        WHERE user_id = $1::uuid
          AND dataset_id = $2::uuid
          AND status = ANY($3::text[])
        LIMIT 1
        """,
        current_user.id,
        dataset_id,
        list(ACTIVE_DATASET_RUN_STATES),
    )
    if active_run_exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active run is using this dataset; the run must complete or be stopped first",
        )

    await pool.execute(
        """
        DELETE FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        dataset_id,
        current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
