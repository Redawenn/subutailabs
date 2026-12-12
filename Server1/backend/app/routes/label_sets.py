import json
import uuid
from typing import Any, Dict, List

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response, status

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import SavedLabelSetCreateRequest, SavedLabelSetPatchRequest, SavedLabelSetResponse
from ..repositories import row_to_iso_str
from ..services.entitlements import ensure_entity_create_allowed, resolve_entitlement_context
from ..utils.json_utils import parse_json_dict_strict, parse_json_list_strict
from ..utils.label_compile_utils import compile_label_spec_or_422


router = APIRouter(prefix="/api/v1/label-sets", tags=["label-sets"])
ACTIVE_LABEL_RUN_STATES = ("created", "queued", "running", "uploading_results")


def _row_to_response(row: asyncpg.Record) -> SavedLabelSetResponse:
    return SavedLabelSetResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        description=row["description"],
        label_spec=(
            {}
            if row["label_spec_json"] is None
            else parse_json_dict_strict(
                row["label_spec_json"],
                field_name="label_spec_json",
                subject_label="Label set",
            )
        ),
        canonical_label_spec=(
            {}
            if row["canonical_label_spec_json"] is None
            else parse_json_dict_strict(
                row["canonical_label_spec_json"],
                field_name="canonical_label_spec_json",
                subject_label="Label set",
            )
        ),
        label_spec_hash=str(row["label_spec_hash"]),
        objective=str(row["objective"]),
        output_format=str(row["output_format"]),
        target_column=str(row["target_column"]),
        class_mapping=(
            {}
            if row["class_mapping_json"] is None
            else parse_json_dict_strict(
                row["class_mapping_json"],
                field_name="class_mapping_json",
                subject_label="Label set",
            )
        ),
        required_source_groups=(
            []
            if row["required_source_groups_json"] is None
            else parse_json_list_strict(
                row["required_source_groups_json"],
                field_name="required_source_groups_json",
                subject_label="Label set",
            )
        ),
        status=str(row["status"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
        updated_at=row_to_iso_str(row["updated_at"]) or "",
    )


def _insert_values_from_compiled(payload: SavedLabelSetCreateRequest, compiled: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "label_spec_json": json.dumps(payload.label_spec, ensure_ascii=True),
        "canonical_label_spec_json": json.dumps(dict(compiled["canonical_label_spec"]), ensure_ascii=True),
        "label_spec_hash": str(compiled["label_spec_hash"]),
        "objective": str(compiled["objective"]),
        "output_format": str(compiled["output_format"]),
        "target_column": str(compiled["target_column"]),
        "class_mapping_json": json.dumps(dict(compiled["class_mapping"]), ensure_ascii=True),
        "required_source_fields_json": json.dumps(list(compiled["required_source_fields"]), ensure_ascii=True),
        "required_source_groups_json": json.dumps(list(compiled["required_source_groups"]), ensure_ascii=True),
        "horizon_bars": int(compiled["horizon_bars"]),
        "schema_version": int(compiled["schema_version"]),
        "label_engine_version": str(compiled["label_engine_version"]),
    }


@router.get("", response_model=List[SavedLabelSetResponse])
async def list_saved_label_sets(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            id,
            name,
            description,
            label_spec_json,
            canonical_label_spec_json,
            label_spec_hash,
            objective,
            output_format,
            target_column,
            class_mapping_json,
            required_source_groups_json,
            status,
            created_at,
            updated_at
        FROM saved_label_sets
        WHERE user_id = $1::uuid
        ORDER BY updated_at DESC
        """,
        current_user.id,
    )
    return [_row_to_response(row) for row in rows]


@router.post("", response_model=SavedLabelSetResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_label_set(
    payload: SavedLabelSetCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    compiled = compile_label_spec_or_422(payload.label_spec)
    values = _insert_values_from_compiled(payload, compiled)
    label_set_id = str(uuid.uuid4())

    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_label_sets",
                limit_key="max_label_sets",
            )
            try:
                row = await conn.fetchrow(
                    """
                    INSERT INTO saved_label_sets (
                        id,
                        user_id,
                        name,
                        description,
                        label_spec_json,
                        canonical_label_spec_json,
                        label_spec_hash,
                        objective,
                        output_format,
                        target_column,
                        class_mapping_json,
                        required_source_fields_json,
                        required_source_groups_json,
                        horizon_bars,
                        schema_version,
                        label_engine_version,
                        status
                    )
                    VALUES (
                        $1::uuid,
                        $2::uuid,
                        $3,
                        $4,
                        $5::jsonb,
                        $6::jsonb,
                        $7,
                        $8,
                        $9,
                        $10,
                        $11::jsonb,
                        $12::jsonb,
                        $13::jsonb,
                        $14,
                        $15,
                        $16,
                        'ready'
                    )
                    RETURNING
                        id,
                        name,
                        description,
                        label_spec_json,
                        canonical_label_spec_json,
                        label_spec_hash,
                        objective,
                        output_format,
                        target_column,
                        class_mapping_json,
                        required_source_groups_json,
                        status,
                        created_at,
                        updated_at
                    """,
                    label_set_id,
                    current_user.id,
                    payload.name.strip(),
                    payload.description,
                    values["label_spec_json"],
                    values["canonical_label_spec_json"],
                    values["label_spec_hash"],
                    values["objective"],
                    values["output_format"],
                    values["target_column"],
                    values["class_mapping_json"],
                    values["required_source_fields_json"],
                    values["required_source_groups_json"],
                    values["horizon_bars"],
                    values["schema_version"],
                    values["label_engine_version"],
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A label set with the same name already exists") from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Label set could not be saved")
    return _row_to_response(row)


@router.patch("/{label_set_id}", response_model=SavedLabelSetResponse)
async def patch_saved_label_set(
    label_set_id: str,
    payload: SavedLabelSetPatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT
            id,
            name,
            description,
            label_spec_json
        FROM saved_label_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
          AND status = 'ready'
        """,
        label_set_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")

    resolved_name = payload.name.strip() if payload.name is not None else str(existing["name"])
    resolved_description = payload.description if payload.description is not None else existing["description"]
    resolved_label_spec = (
        payload.label_spec
        if payload.label_spec is not None
        else parse_json_dict_strict(
            existing["label_spec_json"],
            field_name="label_spec_json",
            subject_label="Label set",
        )
    )
    compiled = compile_label_spec_or_422(resolved_label_spec)
    values = {
        **_insert_values_from_compiled(
            SavedLabelSetCreateRequest(
                name=resolved_name,
                description=resolved_description,
                label_spec=resolved_label_spec,
            ),
            compiled,
        )
    }

    try:
        row = await pool.fetchrow(
            """
            UPDATE saved_label_sets
            SET
                name = $3,
                description = $4,
                label_spec_json = $5::jsonb,
                canonical_label_spec_json = $6::jsonb,
                label_spec_hash = $7,
                objective = $8,
                output_format = $9,
                target_column = $10,
                class_mapping_json = $11::jsonb,
                required_source_fields_json = $12::jsonb,
                required_source_groups_json = $13::jsonb,
                horizon_bars = $14,
                schema_version = $15,
                label_engine_version = $16,
                updated_at = NOW()
            WHERE id = $1::uuid
              AND user_id = $2::uuid
            RETURNING
                id,
                name,
                description,
                label_spec_json,
                canonical_label_spec_json,
                label_spec_hash,
                objective,
                output_format,
                target_column,
                class_mapping_json,
                required_source_groups_json,
                status,
                created_at,
                updated_at
            """,
            label_set_id,
            current_user.id,
            resolved_name,
            resolved_description,
            values["label_spec_json"],
            values["canonical_label_spec_json"],
            values["label_spec_hash"],
            values["objective"],
            values["output_format"],
            values["target_column"],
            values["class_mapping_json"],
            values["required_source_fields_json"],
            values["required_source_groups_json"],
            values["horizon_bars"],
            values["schema_version"],
            values["label_engine_version"],
        )
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A label set with the same name already exists") from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")
    return _row_to_response(row)


@router.delete("/{label_set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_label_set(
    label_set_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT status
        FROM saved_label_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        label_set_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Label set not found")

    active_run_exists = await pool.fetchval(
        """
        SELECT 1
        FROM runs
        WHERE user_id = $1::uuid
          AND label_set_id = $2::uuid
          AND status = ANY($3::text[])
        LIMIT 1
        """,
        current_user.id,
        label_set_id,
        list(ACTIVE_LABEL_RUN_STATES),
    )
    if active_run_exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active run is using this label set; the run must complete or be stopped first",
        )

    await pool.execute(
        """
        DELETE FROM saved_label_sets
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        label_set_id,
        current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
