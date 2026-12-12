import uuid
import json
from typing import Any, Dict, List

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from services.shared_contracts.feature_engine import collect_required_source_groups_from_compiled_cards
from services.shared_contracts.indicator_catalog import list_indicator_catalog
from services.shared_contracts.preview_contracts import (
    FeaturePreviewRequestMessage,
    FeaturePreviewResponseMessage,
)
from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import (
    FeaturePreviewTable,
    FeatureSetPreviewRequest,
    FeatureSetPreviewResponse,
    FeatureValidationCheck,
    FeatureValidationSummary,
    IndicatorCatalogItemResponse,
    SavedFeatureSetCreateRequest,
    SavedFeatureSetPatchRequest,
    SavedFeatureSetResponse,
)
from ..repositories import row_to_iso_str
from ..services.entitlements import (
    ensure_entity_create_allowed,
    ensure_feature_plan_allowed,
    resolve_entitlement_context,
)
from ..utils.feature_compile_utils import compile_feature_plan_or_422
from ..utils.json_utils import parse_json_dict_strict, parse_json_list_strict


RUNTIME_SOURCE_GROUPS = {"aggtrade", "metrics", "markprice"}
ACTIVE_FEATURE_SET_RUN_STATES = ("created", "queued", "running", "uploading_results")

router = APIRouter(prefix="/api/v1/feature-sets", tags=["feature-sets"])


@router.get("/indicator-catalog", response_model=List[IndicatorCatalogItemResponse])
async def get_indicator_catalog(
    _current_user=Depends(get_current_user),
):
    return [IndicatorCatalogItemResponse(**item) for item in list_indicator_catalog()]


def _collect_required_source_groups(compiled_cards: List[Dict[str, Any]]) -> List[str]:
    ordered = collect_required_source_groups_from_compiled_cards(compiled_cards)
    if not ordered:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The feature set must produce at least one runtime source group",
        )
    return ordered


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


def _assert_dataset_covers_feature_groups(*, dataset_groups: List[str], feature_groups: List[str]):
    missing = [group for group in feature_groups if group not in set(dataset_groups)]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"The dataset does not cover the feature source groups: {', '.join(missing)}",
        )


def _build_validation_summary() -> FeatureValidationSummary:
    return FeatureValidationSummary(
        status="valid",
        checks=[
            FeatureValidationCheck(key="compile", label="Backend compile passed", status="passed"),
            FeatureValidationCheck(key="graph_dag", label="No circular dependencies", status="passed"),
            FeatureValidationCheck(key="output_valid", label="One connected output per custom feature", status="passed"),
            FeatureValidationCheck(key="source_groups", label="Dataset covers required source groups", status="passed"),
            FeatureValidationCheck(key="preview_rows", label="Preview rows computed from sample data", status="passed"),
        ],
    )


def _row_to_response(row: asyncpg.Record) -> SavedFeatureSetResponse:
    return SavedFeatureSetResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        description=row["description"],
        feature_mode=str(row["feature_mode"]),
        feature_plan_ui_spec=(
            {}
            if row["feature_plan_ui_spec"] is None
            else parse_json_dict_strict(
                row["feature_plan_ui_spec"],
                field_name="feature_plan_ui_spec",
                subject_label="Feature set",
            )
        ),
        canonical_plan_hash=str(row["canonical_plan_hash"]),
        max_lookback_bars=int(row["max_lookback_bars"]),
        schema_version=int(row["schema_version"]),
        op_catalog_version=int(row["op_catalog_version"]),
        feature_columns=(
            []
            if row["feature_columns_json"] is None
            else parse_json_list_strict(
                row["feature_columns_json"],
                field_name="feature_columns_json",
                subject_label="Feature set",
            )
        ),
        required_source_groups=(
            []
            if row["required_source_groups_json"] is None
            else parse_json_list_strict(
                row["required_source_groups_json"],
                field_name="required_source_groups_json",
                subject_label="Feature set",
            )
        ),
        status=str(row["status"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
        updated_at=row_to_iso_str(row["updated_at"]) or "",
    )


@router.get("", response_model=List[SavedFeatureSetResponse])
async def list_saved_feature_sets(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            id,
            name,
            description,
            feature_mode,
            feature_plan_ui_spec,
            canonical_plan_hash,
            max_lookback_bars,
            schema_version,
            op_catalog_version,
            feature_columns_json,
            required_source_groups_json,
            status,
            created_at,
            updated_at
        FROM saved_feature_sets
        WHERE user_id = $1::uuid
        ORDER BY updated_at DESC
        """,
        current_user.id,
    )
    return [_row_to_response(row) for row in rows]


@router.post("/preview", response_model=FeatureSetPreviewResponse)
async def preview_feature_set(
    payload: FeatureSetPreviewRequest,
    request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
        dataset_row = await conn.fetchrow(
            """
            SELECT
                id,
                user_id,
                name,
                symbol,
                timeframe,
                train_start_date,
                train_end_date,
                source_groups_json,
                status
            FROM saved_datasets
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            """,
            str(payload.dataset_id),
            current_user.id,
        )
    if dataset_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if str(dataset_row["status"]) != "ready":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Dataset is not ready")

    # The feature plan is timeframe-independent; the preview is computed on the selected dataset's timeframe.
    compiled = compile_feature_plan_or_422(payload.feature_mode, payload.feature_plan_ui_spec)
    ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled["cards"]))
    required_source_groups = _collect_required_source_groups(list(compiled["cards"]))
    dataset_groups = _parse_runtime_source_groups(
        dataset_row["source_groups_json"],
        field_name="saved_datasets.source_groups_json",
    )
    _assert_dataset_covers_feature_groups(
        dataset_groups=dataset_groups,
        feature_groups=required_source_groups,
    )

    # The data-reading step of the feature preview runs in Server2's preview_service
    # (close to the data, timeframe-aware). Server1 gets the result via synchronous NATS request/reply.
    settings = request.app.state.settings
    nats_bus = request.app.state.nats_bus
    preview_request = FeaturePreviewRequestMessage(
        request_id=str(uuid.uuid4()),
        user_id=str(current_user.id),
        symbol=str(dataset_row["symbol"]).upper().strip(),
        timeframe=str(dataset_row["timeframe"]).strip(),
        start_date=str(dataset_row["train_start_date"]).strip(),
        end_date=str(dataset_row["train_end_date"]).strip(),
        feature_plan=dict(compiled["canonical_plan_payload"]),
        feature_columns=list(compiled["feature_columns"]),
        max_lookback_bars=int(compiled["max_lookback_bars"]),
        limit=int(payload.limit),
    )
    try:
        reply_raw = await nats_bus.request_json(
            settings.feature_preview_subject,
            preview_request.model_dump(mode="python"),
            timeout=settings.feature_preview_timeout_seconds,
        )
    except Exception as exc:  # timeout / connection - the service did not respond
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The feature preview service did not respond",
        ) from exc

    reply = FeaturePreviewResponseMessage(**reply_raw)
    if not reply.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(reply.error or "Feature preview could not be computed"),
        )
    columns, rows = list(reply.columns), list(reply.rows)

    return FeatureSetPreviewResponse(
        feature_mode=str(compiled["feature_mode"]),
        timeframe=str(dataset_row["timeframe"]).strip(),
        schema_version=int(compiled["schema_version"]),
        op_catalog_version=int(compiled["op_catalog_version"]),
        canonical_plan_hash=str(compiled["canonical_plan_hash"]),
        max_lookback_bars=int(compiled["max_lookback_bars"]),
        feature_columns=list(compiled["feature_columns"]),
        required_source_groups=required_source_groups,
        validation=_build_validation_summary(),
        preview=FeaturePreviewTable(columns=columns, row_count=len(rows), rows=rows),
    )


@router.post("", response_model=SavedFeatureSetResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_feature_set(
    payload: SavedFeatureSetCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    feature_set_id = str(uuid.uuid4())
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_feature_sets",
                limit_key="max_feature_sets",
            )
            compiled = compile_feature_plan_or_422(payload.feature_mode, payload.feature_plan_ui_spec)
            ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled["cards"]))
            required_source_groups = _collect_required_source_groups(list(compiled["cards"]))

            try:
                row = await conn.fetchrow(
                    """
                    INSERT INTO saved_feature_sets (
                        id,
                        user_id,
                        name,
                        description,
                        feature_mode,
                        feature_plan_ui_spec,
                        canonical_plan_payload_json,
                        canonical_plan_hash,
                        max_lookback_bars,
                        schema_version,
                        op_catalog_version,
                        feature_columns_json,
                        required_source_groups_json,
                        status
                    )
                    VALUES (
                        $1::uuid,
                        $2::uuid,
                        $3,
                        $4,
                        $5,
                        $6::jsonb,
                        $7::jsonb,
                        $8,
                        $9,
                        $10,
                        $11,
                        $12::jsonb,
                        $13::jsonb,
                        $14
                    )
                    RETURNING
                        id,
                        name,
                        description,
                        feature_mode,
                        feature_plan_ui_spec,
                        canonical_plan_hash,
                        max_lookback_bars,
                        schema_version,
                        op_catalog_version,
                        feature_columns_json,
                        required_source_groups_json,
                        status,
                        created_at,
                        updated_at
                    """,
                    feature_set_id,
                    current_user.id,
                    payload.name.strip(),
                    payload.description,
                    str(compiled["feature_mode"]),
                    json.dumps(payload.feature_plan_ui_spec, ensure_ascii=True),
                    json.dumps(dict(compiled["canonical_plan_payload"]), ensure_ascii=True),
                    str(compiled["canonical_plan_hash"]),
                    int(compiled["max_lookback_bars"]),
                    int(compiled["schema_version"]),
                    int(compiled["op_catalog_version"]),
                    json.dumps(list(compiled["feature_columns"]), ensure_ascii=True),
                    json.dumps(required_source_groups, ensure_ascii=True),
                    "ready",
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A feature set with the same name already exists",
                ) from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Feature set could not be saved")
    return _row_to_response(row)


@router.patch("/{feature_set_id}", response_model=SavedFeatureSetResponse)
async def patch_saved_feature_set(
    feature_set_id: str,
    payload: SavedFeatureSetPatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT
            id,
            name,
            description,
            timeframe,
            feature_mode,
            feature_plan_ui_spec
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
          AND status = 'ready'
        """,
        feature_set_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")

    resolved_name = payload.name.strip() if payload.name is not None else str(existing["name"])
    resolved_description = payload.description if payload.description is not None else existing["description"]
    resolved_feature_mode = payload.feature_mode or str(existing["feature_mode"])
    resolved_ui_spec = (
        payload.feature_plan_ui_spec
        if payload.feature_plan_ui_spec is not None
        else (
            {}
            if existing["feature_plan_ui_spec"] is None
            else parse_json_dict_strict(
                existing["feature_plan_ui_spec"],
                field_name="feature_plan_ui_spec",
                subject_label="Feature set",
            )
        )
    )
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
            compiled = compile_feature_plan_or_422(resolved_feature_mode, resolved_ui_spec)
            ensure_feature_plan_allowed(entitlement_ctx, compiled_cards=list(compiled["cards"]))
            required_source_groups = _collect_required_source_groups(list(compiled["cards"]))

            try:
                row = await conn.fetchrow(
                    """
                    UPDATE saved_feature_sets
                    SET
                        name = $3,
                        description = $4,
                        feature_mode = $5,
                        feature_plan_ui_spec = $6::jsonb,
                        canonical_plan_payload_json = $7::jsonb,
                        canonical_plan_hash = $8,
                        max_lookback_bars = $9,
                        schema_version = $10,
                        op_catalog_version = $11,
                        feature_columns_json = $12::jsonb,
                        required_source_groups_json = $13::jsonb,
                        updated_at = NOW()
                    WHERE id = $1::uuid
                      AND user_id = $2::uuid
                    RETURNING
                        id,
                        name,
                        description,
                        feature_mode,
                        feature_plan_ui_spec,
                        canonical_plan_hash,
                        max_lookback_bars,
                        schema_version,
                        op_catalog_version,
                        feature_columns_json,
                        required_source_groups_json,
                        status,
                        created_at,
                        updated_at
                    """,
                    feature_set_id,
                    current_user.id,
                    resolved_name,
                    resolved_description,
                    str(compiled["feature_mode"]),
                    json.dumps(resolved_ui_spec, ensure_ascii=True),
                    json.dumps(dict(compiled["canonical_plan_payload"]), ensure_ascii=True),
                    str(compiled["canonical_plan_hash"]),
                    int(compiled["max_lookback_bars"]),
                    int(compiled["schema_version"]),
                    int(compiled["op_catalog_version"]),
                    json.dumps(list(compiled["feature_columns"]), ensure_ascii=True),
                    json.dumps(required_source_groups, ensure_ascii=True),
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A feature set with the same name already exists",
                ) from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")
    return _row_to_response(row)


@router.delete("/{feature_set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_feature_set(
    feature_set_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT status
        FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        feature_set_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feature set not found")

    active_run_exists = await pool.fetchval(
        """
        SELECT 1
        FROM runs
        WHERE user_id = $1::uuid
          AND feature_set_id = $2::uuid
          AND status = ANY($3::text[])
        LIMIT 1
        """,
        current_user.id,
        feature_set_id,
        list(ACTIVE_FEATURE_SET_RUN_STATES),
    )
    if active_run_exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active run is using this feature set; the run must complete or be stopped first",
        )

    await pool.execute(
        """
        DELETE FROM saved_feature_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        feature_set_id,
        current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
