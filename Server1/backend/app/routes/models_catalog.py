import json
import uuid
from typing import Any, Dict, List

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response, status

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import SavedModelCreateRequest, SavedModelPatchRequest, SavedModelResponse
from ..repositories import row_to_iso_str
from ..services.entitlements import (
    ensure_entity_create_allowed,
    ensure_hyperparam_tier_for_model_payload,
    ensure_model_type_allowed,
    get_limit_string,
    resolve_entitlement_context,
)
from ..utils.basic_mode import build_basic_modeltrainer_preset
from ..utils.json_utils import parse_json_dict_strict


router = APIRouter(prefix="/api/v1/models", tags=["models"])

ACTIVE_MODEL_RUN_STATES = ("created", "queued", "running", "uploading_results")
SUPPORTED_LGBM_PARAMS = {
    "learning_rate": float,
    "n_estimators": int,
    "num_leaves": int,
    "max_depth": int,
    "min_child_samples": int,
    "subsample": float,
    "colsample_bytree": float,
    "reg_lambda": float,
}
DEFAULT_PRIMARY_HORIZON_BARS = 3


def _normalize_objective(value: str) -> str:
    raw = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "binary": "binary_classification",
        "binaryclassification": "binary_classification",
        "binary_classification": "binary_classification",
        "classification": "binary_classification",
        "multiclass": "multiclass_classification",
        "multi_class": "multiclass_classification",
        "multi_class_classification": "multiclass_classification",
        "multiclass_classification": "multiclass_classification",
        "regression": "regression",
        "regressor": "regression",
    }
    normalized = aliases.get(raw)
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="objective can only be regression, binary_classification or multiclass_classification",
        )
    return normalized


def _normalize_validation(value: str) -> str:
    raw = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if raw not in {"walk_forward", "holdout"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="validation_strategy can only be walk_forward or holdout",
        )
    return raw


def _coerce_lgbm_params(raw_params: Any) -> Dict[str, Any]:
    if raw_params is None:
        return {}
    if not isinstance(raw_params, dict):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="lightgbm_params must be an object")
    normalized: Dict[str, Any] = {}
    for key, caster in SUPPORTED_LGBM_PARAMS.items():
        if key not in raw_params:
            continue
        value = raw_params[key]
        try:
            coerced = caster(value)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid LightGBM parameter: {key}",
            ) from exc
        if caster is int and coerced <= 0 and not (key == "max_depth" and coerced == -1):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{key} must be positive")
        if caster is float and not (coerced == coerced):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{key} must be finite")
        normalized[key] = coerced
    return normalized


def _existing_json(existing) -> Dict[str, Any]:
    if not existing or existing["modeltrainer_json"] is None:
        return {}
    return parse_json_dict_strict(
        existing["modeltrainer_json"],
        field_name="modeltrainer_json",
        subject_label="Model",
    )


def _preset_params_or_422(preset_key: str) -> Dict[str, Any]:
    normalized = str(preset_key or "").strip().lower()
    if normalized not in {"fast", "balanced", "deeper"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="preset_key can only be fast, balanced or deeper",
        )
    return dict(build_basic_modeltrainer_preset(normalized).get("lightgbm_params") or {})


def _normalize_model_payload(
    payload: SavedModelCreateRequest | SavedModelPatchRequest,
    *,
    entitlement_ctx,
    existing=None,
) -> Dict[str, Any]:
    model_type = str(payload.model_type or (existing["model_type"] if existing else "")).strip()
    if model_type.lower() != "lightgbm":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Only LightGBM is supported")
    ensure_model_type_allowed(entitlement_ctx, model_type=model_type)

    objective = _normalize_objective(str(payload.objective or (existing["objective"] if existing else "")))
    validation = _normalize_validation(
        str(payload.validation_strategy or (existing["validation_strategy"] if existing else ""))
    )

    modeltrainer = dict(payload.modeltrainer) if payload.modeltrainer is not None else _existing_json(existing)
    resolved_preset_key = (
        str(payload.preset_key).strip().lower()
        if payload.preset_key is not None
        else str(existing["model_preset_key"]).strip().lower() if existing and existing["model_preset_key"] is not None else None
    )
    if resolved_preset_key == "":
        resolved_preset_key = None

    hyperparam_tier = get_limit_string(entitlement_ctx, "hyperparam_tier", default="editable").lower()
    preset_lgbm_params = (
        _coerce_lgbm_params(_preset_params_or_422(resolved_preset_key))
        if resolved_preset_key
        else None
    )
    raw_params = modeltrainer.get("lightgbm_params")
    if preset_lgbm_params is not None and raw_params in (None, {}, ""):
        raw_params = dict(preset_lgbm_params)
    lgbm_params = _coerce_lgbm_params(raw_params)
    ensure_hyperparam_tier_for_model_payload(
        entitlement_ctx,
        preset_key=resolved_preset_key,
        lightgbm_params=lgbm_params,
        preset_lightgbm_params=preset_lgbm_params,
    )
    if hyperparam_tier == "preset_only":
        if not resolved_preset_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "HYPERPARAM_TIER_FORBIDDEN",
                    "limit_key": "hyperparam_tier",
                    "plan_key": entitlement_ctx.plan_key,
                    "required_plan": "starter",
                    "upgrade_hint": "Free plan requires a preset model profile.",
                },
            )
        lgbm_params = dict(preset_lgbm_params or {})

    existing_horizon = modeltrainer.get("primary_horizon_bars")
    try:
        primary_horizon_bars = int(existing_horizon) if existing_horizon is not None else DEFAULT_PRIMARY_HORIZON_BARS
    except (TypeError, ValueError):
        primary_horizon_bars = DEFAULT_PRIMARY_HORIZON_BARS
    if primary_horizon_bars <= 0:
        primary_horizon_bars = DEFAULT_PRIMARY_HORIZON_BARS
    modeltrainer["model_name"] = "lightgbm"
    modeltrainer["primary_horizon_bars"] = primary_horizon_bars
    modeltrainer["validation_strategy"] = validation
    modeltrainer["optimizer_enabled"] = False
    modeltrainer["shap_enabled"] = False
    modeltrainer["lightgbm_params"] = lgbm_params
    modeltrainer.setdefault("n_folds", 5 if validation == "walk_forward" else 1)

    return {
        "model_type": "LightGBM",
        "objective": objective,
        "validation_strategy": validation,
        "preset_key": resolved_preset_key,
        "modeltrainer": modeltrainer,
    }


def _row_to_response(row: asyncpg.Record) -> SavedModelResponse:
    return SavedModelResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        description=row["description"],
        model_type=str(row["model_type"]),
        objective=str(row["objective"]),
        validation_strategy=str(row["validation_strategy"]),
        preset_key=str(row["model_preset_key"]) if row["model_preset_key"] is not None else None,
        modeltrainer=(
            {}
            if row["modeltrainer_json"] is None
            else parse_json_dict_strict(
                row["modeltrainer_json"],
                field_name="modeltrainer_json",
                subject_label="Model",
            )
        ),
        status=str(row["status"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
        updated_at=row_to_iso_str(row["updated_at"]) or "",
    )


@router.get("", response_model=List[SavedModelResponse])
async def list_saved_models(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT
            id,
            name,
            description,
            model_type,
            objective,
            validation_strategy,
            model_preset_key,
            modeltrainer_json,
            status,
            created_at,
            updated_at
        FROM saved_models
        WHERE user_id = $1::uuid
        ORDER BY updated_at DESC
        """,
        current_user.id,
    )
    return [_row_to_response(row) for row in rows]


@router.post("", response_model=SavedModelResponse, status_code=status.HTTP_201_CREATED)
async def create_saved_model(
    payload: SavedModelCreateRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    model_id = str(uuid.uuid4())
    async with pool.acquire() as conn:
        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            await ensure_entity_create_allowed(
                conn,
                ctx=entitlement_ctx,
                table_name="saved_models",
                limit_key="max_models",
            )
            normalized = _normalize_model_payload(payload, entitlement_ctx=entitlement_ctx)
            try:
                row = await conn.fetchrow(
                    """
                    INSERT INTO saved_models (
                        id,
                        user_id,
                        name,
                        description,
                        model_type,
                        objective,
                        validation_strategy,
                        model_preset_key,
                        modeltrainer_json,
                        status
                    )
                    VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9::jsonb, 'ready')
                    RETURNING
                        id,
                        name,
                        description,
                        model_type,
                        objective,
                        validation_strategy,
                        model_preset_key,
                        modeltrainer_json,
                        status,
                        created_at,
                        updated_at
                    """,
                    model_id,
                    current_user.id,
                    payload.name.strip(),
                    payload.description,
                    normalized["model_type"],
                    normalized["objective"],
                    normalized["validation_strategy"],
                    normalized["preset_key"],
                    json.dumps(normalized["modeltrainer"], ensure_ascii=True),
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A model with the same name already exists") from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Model could not be saved")
    return _row_to_response(row)


@router.patch("/{model_id}", response_model=SavedModelResponse)
async def patch_saved_model(
    model_id: str,
    payload: SavedModelPatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        existing = await conn.fetchrow(
            """
            SELECT
                id,
                name,
                description,
                model_type,
                objective,
                validation_strategy,
                model_preset_key,
                modeltrainer_json,
                status
            FROM saved_models
            WHERE id = $1::uuid
              AND user_id = $2::uuid
              AND status = 'ready'
            """,
            model_id,
            current_user.id,
        )
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")

        async with conn.transaction():
            entitlement_ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)
            resolved_name = payload.name.strip() if payload.name is not None else str(existing["name"])
            resolved_description = payload.description if payload.description is not None else existing["description"]
            normalized = _normalize_model_payload(payload, entitlement_ctx=entitlement_ctx, existing=existing)

            try:
                row = await conn.fetchrow(
                    """
                    UPDATE saved_models
                    SET
                        name = $3,
                        description = $4,
                        model_type = $5,
                        objective = $6,
                        validation_strategy = $7,
                        model_preset_key = $8,
                        modeltrainer_json = $9::jsonb,
                        updated_at = NOW()
                    WHERE id = $1::uuid
                      AND user_id = $2::uuid
                    RETURNING
                        id,
                        name,
                        description,
                        model_type,
                        objective,
                        validation_strategy,
                        model_preset_key,
                        modeltrainer_json,
                        status,
                        created_at,
                        updated_at
                    """,
                    model_id,
                    current_user.id,
                    resolved_name,
                    resolved_description,
                    normalized["model_type"],
                    normalized["objective"],
                    normalized["validation_strategy"],
                    normalized["preset_key"],
                    json.dumps(normalized["modeltrainer"], ensure_ascii=True),
                )
            except asyncpg.UniqueViolationError as exc:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A model with the same name already exists") from exc

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")
    return _row_to_response(row)


@router.delete("/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_saved_model(
    model_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    existing = await pool.fetchrow(
        """
        SELECT status
        FROM saved_models
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        model_id,
        current_user.id,
    )
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model not found")

    active_run_exists = await pool.fetchval(
        """
        SELECT 1
        FROM runs
        WHERE user_id = $1::uuid
          AND model_id = $2::uuid
          AND status = ANY($3::text[])
        LIMIT 1
        """,
        current_user.id,
        model_id,
        list(ACTIVE_MODEL_RUN_STATES),
    )
    if active_run_exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An active run is using this model; the run must complete or be stopped first",
        )

    await pool.execute(
        """
        DELETE FROM saved_models
        WHERE id = $1::uuid
          AND user_id = $2::uuid
        """,
        model_id,
        current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
