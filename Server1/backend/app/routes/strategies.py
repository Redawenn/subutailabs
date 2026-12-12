import json
import uuid
from typing import Any, Dict, List

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response, status

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import (
    SavedStrategyCreateRequest,
    SavedStrategyPatchRequest,
    SavedStrategyResponse,
    StrategyPreviewRequest,
    StrategyPreviewResponse,
    StrategyValidationCheck,
    StrategyValidationSummary,
)
from ..repositories import row_to_iso_str
from ..services.entitlements import ensure_entity_create_allowed, get_required_limit_int, resolve_entitlement_context
from ..utils.json_utils import parse_json_list_strict
from ..utils.strategy_compile_utils import compile_strategy_or_422


ACTIVE_STRATEGY_RUN_STATES = ("created", "queued", "running", "uploading_results")
RUNTIME_SOURCE_GROUPS = {"aggtrade", "metrics", "markprice"}

router = APIRouter(prefix="/api/v1/strategies", tags=["strategies"])


def _parse_runtime_source_groups(raw: Any, *, field_name: str) -> List[str]:
    groups: List[str] = []
    seen = set()
    for item in parse_json_list_strict(raw, field_name=field_name, subject_label=""):
        group = str(item or "").strip().lower()
        if not group:
            continue
        if group not in RUNTIME_SOURCE_GROUPS:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Unsupported runtime source group: {group}",
            )
        if group in seen:
            continue
        seen.add(group)
        groups.append(group)
    return groups


def _strategy_limits_from_entitlement(ctx) -> Dict[str, int]:
    return {
        "max_entry_rules": int(get_required_limit_int(ctx, "max_strategy_entry_rules")),
        "max_exit_rules": int(get_required_limit_int(ctx, "max_strategy_exit_rules")),
        "max_conditions_per_rule": int(get_required_limit_int(ctx, "max_strategy_conditions_per_rule")),
        "max_total_conditions": int(get_required_limit_int(ctx, "max_strategy_total_conditions")),
    }


def _assert_feature_groups_supported_by_dataset(*, dataset_groups: List[str], feature_groups: List[str]) -> None:
    missing = [group for group in feature_groups if group not in set(dataset_groups)]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"The dataset does not cover the feature source groups: {', '.join(missing)}",
        )


def _validation_summary() -> StrategyValidationSummary:
    return StrategyValidationSummary(
        status="valid",
        checks=[
            StrategyValidationCheck(key="compile", label="Strategy compile passed", status="passed"),
            StrategyValidationCheck(key="feature_match", label="Feature set columns satisfy required features", status="passed"),
            StrategyValidationCheck(key="dataset_compat", label="Dataset covers feature source groups", status="passed"),
        ],
    )


def _parse_json_list_any(raw: Any, *, field_name: str) -> List[Any]:
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"{field_name} must be a list",
            ) from exc
    if isinstance(value, list):
        return list(value)
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"{field_name} must be a list",
    )


def _row_to_response(row: asyncpg.Record) -> SavedStrategyResponse:
    return SavedStrategyResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        description=row["description"],
        dataset_id=str(row["dataset_id"]),
        dataset_name=str(row["dataset_name"]) if row["dataset_name"] is not None else None,
        feature_set_id=str(row["feature_set_id"]),
        feature_set_name=str(row["feature_set_name"]) if row["feature_set_name"] is not None else None,
        timeframe=str(row["timeframe"]),
        direction=str(row["direction"]),
        entry_rules=_parse_json_list_any(row["entry_rules_json"], field_name="entry_rules_json"),
        exit_rules=_parse_json_list_any(row["exit_rules_json"], field_name="exit_rules_json"),
        required_features=parse_json_list_strict(
            row["required_features_json"],
            field_name="required_features_json",
            subject_label="Strategy",
        ),
        canonical_strategy_hash=str(row["canonical_strategy_hash"]),
        schema_version=int(row["schema_version"]),
        op_catalog_version=int(row["op_catalog_version"]),
        status=str(row["status"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
        updated_at=row_to_iso_str(row["updated_at"]) or "",
    )


async def _load_dataset_and_feature_set(
    *,
    conn: asyncpg.Connection,
    user_id: str,
    dataset_id: str,
    feature_set_id: str,
) -> Dict[str, asyncpg.Record]:
    dataset_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            timeframe,
            source_groups_json,
            status
        FROM saved_datasets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        dataset_id,
        user_id,
    )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if str(dataset_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Dataset is not ready")

    feature_set_row = await conn.fetchrow(
        """
        SELECT
            id,
            user_id,
            name,
            feature_columns_json,
            required_source_groups_json,
            status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        feature_set_id,
        user_id,
    )
    if feature_set_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")
    if str(feature_set_row["status"] or "").strip().lower() != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Feature set is not ready")

    dataset_groups = _parse_runtime_source_groups(
        dataset_row["source_groups_json"],
        field_name="saved_datasets.source_groups_json",
    )
    feature_groups = _parse_runtime_source_groups(
        feature_set_row["required_source_groups_json"],
        field_name="saved_feature_sets.required_source_groups_json",
    )
    _assert_feature_groups_supported_by_dataset(
        dataset_groups=dataset_groups,
        feature_groups=feature_groups,
    )

    return {"dataset": dataset_row, "feature_set": feature_set_row}


@router.get("", response_model=List[SavedStrategyResponse])
async def list_saved_strategies(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            s.id,
            s.name,
            s.description,
            s.dataset_id,
            s.feature_set_id,
            s.timeframe,
            s.direction,
            s.entry_rules_json,
            s.exit_rules_json,
            s.required_features_json,
            s.canonical_strategy_hash,
            s.schema_version,
            s.op_catalog_version,
            s.status,
            s.created_at,
            s.updated_at,
            d.name AS dataset_name,
            f.name AS feature_set_name
        FROM saved_strategies s
        LEFT JOIN saved_datasets d ON d.id = s.dataset_id
        LEFT JOIN saved_feature_sets f ON f.id = s.feature_set_id
        WHERE s.user_id = $1::uuid
        ORDER BY s.updated_at DESC
        """,
        current_user.id,
    )
    return [_row_to_response(row) for row in rows]


@router.post("/preview", response_model=StrategyPreviewResponse)
async def preview_strategy(
    payload: StrategyPreviewRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        strategy_limits = _strategy_limits_from_entitlement(entitlement_ctx)
        relation_rows = await _load_dataset_and_feature_set(
            conn=conn,
            user_id=current_user.id,
            dataset_id=str(payload.dataset_id),
            feature_set_id=str(payload.feature_set_id),
        )
    feature_set_row = relation_rows["feature_set"]
    feature_columns = parse_json_list_strict(
        feature_set_row["feature_columns_json"],
        field_name="saved_feature_sets.feature_columns_json",
        subject_label="Feature set",
    )
    compiled = compile_strategy_or_422(
        feature_columns=feature_columns,
        direction=payload.direction,
        entry_rules=[dict(item) for item in payload.entry_rules],
        exit_rules=[dict(item) for item in payload.exit_rules],
        max_entry_rules=strategy_limits["max_entry_rules"],
        max_exit_rules=strategy_limits["max_exit_rules"],
        max_conditions_per_rule=strategy_limits["max_conditions_per_rule"],
        max_total_conditions=strategy_limits["max_total_conditions"],
    )

    return StrategyPreviewResponse(
        direction=str(compiled["direction"]),
        required_features=list(compiled["required_features"]),
        canonical_strategy_hash=str(compiled["canonical_strategy_hash"]),
        schema_version=int(compiled["schema_version"]),
        op_catalog_version=int(compiled["op_catalog_version"]),
        validation=_validation_summary(),
    )


@router.post("", response_model=SavedStrategyResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_strategy(
    payload: SavedStrategyCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    strategy_id = str(uuid.uuid4())
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            strategy_limits = _strategy_limits_from_entitlement(entitlement_ctx)
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_strategies",
                limit_key="max_strategies",
            )
            relation_rows = await _load_dataset_and_feature_set(
                conn=conn,
                user_id=current_user.id,
                dataset_id=str(payload.dataset_id),
                feature_set_id=str(payload.feature_set_id),
            )
            dataset_row = relation_rows["dataset"]
            feature_set_row = relation_rows["feature_set"]

            feature_columns = parse_json_list_strict(
                feature_set_row["feature_columns_json"],
                field_name="saved_feature_sets.feature_columns_json",
                subject_label="Feature set",
            )
            compiled = compile_strategy_or_422(
                feature_columns=feature_columns,
                direction=payload.direction,
                entry_rules=[dict(item) for item in payload.entry_rules],
                exit_rules=[dict(item) for item in payload.exit_rules],
                max_entry_rules=strategy_limits["max_entry_rules"],
                max_exit_rules=strategy_limits["max_exit_rules"],
                max_conditions_per_rule=strategy_limits["max_conditions_per_rule"],
                max_total_conditions=strategy_limits["max_total_conditions"],
            )

            try:
                row = await conn.fetchrow(
                    """
                    INSERT INTO saved_strategies (
                        id,
                        user_id,
                        name,
                        description,
                        dataset_id,
                        feature_set_id,
                        timeframe,
                        direction,
                        entry_rules_json,
                        exit_rules_json,
                        required_features_json,
                        canonical_strategy_payload_json,
                        canonical_strategy_hash,
                        schema_version,
                        op_catalog_version,
                        status
                    )
                    VALUES (
                        $1::uuid,
                        $2::uuid,
                        $3,
                        $4,
                        $5::uuid,
                        $6::uuid,
                        $7,
                        $8,
                        $9::jsonb,
                        $10::jsonb,
                        $11::jsonb,
                        $12::jsonb,
                        $13,
                        $14,
                        $15,
                        'ready'
                    )
                    RETURNING
                        id,
                        name,
                        description,
                        dataset_id,
                        feature_set_id,
                        timeframe,
                        direction,
                        entry_rules_json,
                        exit_rules_json,
                        required_features_json,
                        canonical_strategy_hash,
                        schema_version,
                        op_catalog_version,
                        status,
                        created_at,
                        updated_at
                    """,
                    strategy_id,
                    current_user.id,
                    payload.name.strip(),
                    payload.description,
                    str(dataset_row["id"]),
                    str(feature_set_row["id"]),
                    str(dataset_row["timeframe"]),
                    str(compiled["direction"]),
                    json.dumps(list(compiled["entry_rules"]), ensure_ascii=True),
                    json.dumps(list(compiled["exit_rules"]), ensure_ascii=True),
                    json.dumps(list(compiled["required_features"]), ensure_ascii=True),
                    json.dumps(dict(compiled["canonical_strategy_payload"]), ensure_ascii=True),
                    str(compiled["canonical_strategy_hash"]),
                    int(compiled["schema_version"]),
                    int(compiled["op_catalog_version"]),
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A strategy with the same name already exists",
                ) from exc

            joined = await conn.fetchrow(
                """
                SELECT
                    s.*,
                    d.name AS dataset_name,
                    f.name AS feature_set_name
                FROM saved_strategies s
                LEFT JOIN saved_datasets d ON d.id = s.dataset_id
                LEFT JOIN saved_feature_sets f ON f.id = s.feature_set_id
                WHERE s.id = $1::uuid
                """,
                str(row["id"]),
            )

    if joined is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Strategy could not be saved")
    return _row_to_response(joined)


@router.patch("/{strategy_id}", response_model=SavedStrategyResponse)
async def patch_saved_strategy(
    strategy_id: str,
    payload: SavedStrategyPatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            strategy_limits = _strategy_limits_from_entitlement(entitlement_ctx)
            existing = await conn.fetchrow(
                """
                SELECT
                    id,
                    user_id,
                    name,
                    description,
                    dataset_id,
                    feature_set_id,
                    direction,
                    entry_rules_json,
                    exit_rules_json
                FROM saved_strategies
                WHERE id = $1::uuid
                  AND user_id = $2::uuid
                """,
                strategy_id,
                current_user.id,
            )
            if existing is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")

            dataset_id = str(payload.dataset_id or existing["dataset_id"])
            feature_set_id = str(payload.feature_set_id or existing["feature_set_id"])
            direction = str(payload.direction or existing["direction"]).strip().lower()
            entry_rules = (
                [dict(item) for item in payload.entry_rules]
                if payload.entry_rules is not None
                else _parse_json_list_any(
                    existing["entry_rules_json"],
                    field_name="saved_strategies.entry_rules_json",
                )
            )
            exit_rules = (
                [dict(item) for item in payload.exit_rules]
                if payload.exit_rules is not None
                else _parse_json_list_any(
                    existing["exit_rules_json"],
                    field_name="saved_strategies.exit_rules_json",
                )
            )

            relation_rows = await _load_dataset_and_feature_set(
                conn=conn,
                user_id=current_user.id,
                dataset_id=dataset_id,
                feature_set_id=feature_set_id,
            )
            dataset_row = relation_rows["dataset"]
            feature_set_row = relation_rows["feature_set"]
            feature_columns = parse_json_list_strict(
                feature_set_row["feature_columns_json"],
                field_name="saved_feature_sets.feature_columns_json",
                subject_label="Feature set",
            )
            compiled = compile_strategy_or_422(
                feature_columns=feature_columns,
                direction=direction,
                entry_rules=entry_rules,
                exit_rules=exit_rules,
                max_entry_rules=strategy_limits["max_entry_rules"],
                max_exit_rules=strategy_limits["max_exit_rules"],
                max_conditions_per_rule=strategy_limits["max_conditions_per_rule"],
                max_total_conditions=strategy_limits["max_total_conditions"],
            )

            try:
                await conn.execute(
                    """
                    UPDATE saved_strategies
                    SET
                        name = $3,
                        description = $4,
                        dataset_id = $5::uuid,
                        feature_set_id = $6::uuid,
                        timeframe = $7,
                        direction = $8,
                        entry_rules_json = $9::jsonb,
                        exit_rules_json = $10::jsonb,
                        required_features_json = $11::jsonb,
                        canonical_strategy_payload_json = $12::jsonb,
                        canonical_strategy_hash = $13,
                        schema_version = $14,
                        op_catalog_version = $15,
                        updated_at = NOW()
                    WHERE id = $1::uuid
                      AND user_id = $2::uuid
                    """,
                    strategy_id,
                    current_user.id,
                    payload.name.strip() if payload.name is not None else str(existing["name"]),
                    payload.description if payload.description is not None else existing["description"],
                    str(dataset_row["id"]),
                    str(feature_set_row["id"]),
                    str(dataset_row["timeframe"]),
                    str(compiled["direction"]),
                    json.dumps(list(compiled["entry_rules"]), ensure_ascii=True),
                    json.dumps(list(compiled["exit_rules"]), ensure_ascii=True),
                    json.dumps(list(compiled["required_features"]), ensure_ascii=True),
                    json.dumps(dict(compiled["canonical_strategy_payload"]), ensure_ascii=True),
                    str(compiled["canonical_strategy_hash"]),
                    int(compiled["schema_version"]),
                    int(compiled["op_catalog_version"]),
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A strategy with the same name already exists",
                ) from exc

            joined = await conn.fetchrow(
                """
                SELECT
                    s.*,
                    d.name AS dataset_name,
                    f.name AS feature_set_name
                FROM saved_strategies s
                LEFT JOIN saved_datasets d ON d.id = s.dataset_id
                LEFT JOIN saved_feature_sets f ON f.id = s.feature_set_id
                WHERE s.id = $1::uuid
                  AND s.user_id = $2::uuid
                """,
                strategy_id,
                current_user.id,
            )

    if joined is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")
    return _row_to_response(joined)


@router.delete("/{strategy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_strategy(
    strategy_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            """
            SELECT id, status
            FROM saved_strategies
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            strategy_id,
            current_user.id,
        )
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")

        blocking_run = await conn.fetchval(
            """
            SELECT 1
            FROM runs
            WHERE user_id = $1::uuid
              AND strategy_id = $2::uuid
              AND status = ANY($3::text[])
            LIMIT 1
            """,
            current_user.id,
            strategy_id,
            list(ACTIVE_STRATEGY_RUN_STATES),
        )
        if blocking_run:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An active run is using this strategy; the run must complete or be stopped first",
            )

        command = await conn.execute(
            """
            DELETE FROM saved_strategies
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            strategy_id,
            current_user.id,
        )
        deleted = int(command.split(" ")[-1]) if command else 0
        if deleted < 1:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
