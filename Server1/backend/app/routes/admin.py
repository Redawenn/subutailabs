from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..admin_audit import write_admin_audit_log, write_admin_audit_log_with_connection
from ..database import get_db_pool
from ..dependencies import get_current_admin_user
from ..models import (
    AdminAuditLogListResponse,
    AdminAuditLogResponse,
    AdminMeResponse,
    AdminPlanAssignRequest,
    AdminPlanAssignResponse,
)
from ..rate_limit import enforce_rate_limit
from ..repositories import row_to_iso_str
from ..services.entitlements import parse_plan_key_or_default
from ..utils.json_utils import parse_json_dict_lenient


router = APIRouter(prefix="/api/v1/admin", tags=["admin"], include_in_schema=False)

ADMIN_RATE_LIMIT_PER_MINUTE = 30
VALID_PLAN_KEYS = {"free", "starter", "pro", "enterprise"}
VALID_AUDIT_OUTCOMES = {"success", "denied", "failed"}


async def _enforce_admin_rate_limit(request: Request, *, user_id: str, bucket: str) -> None:
    await enforce_rate_limit(
        request,
        bucket=bucket,
        actor=f"user:{str(user_id).strip()}",
        limit=ADMIN_RATE_LIMIT_PER_MINUTE,
        window_seconds=60,
    )


@router.get("/me", response_model=AdminMeResponse)
async def get_admin_me(
    request: Request,
    current_admin=Depends(get_current_admin_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    await _enforce_admin_rate_limit(request, user_id=current_admin.id, bucket="admin.me")
    await write_admin_audit_log(
        pool,
        actor_user_id=current_admin.id,
        endpoint=request.url.path,
        http_method=request.method,
        action="admin_me",
        outcome="success",
    )
    return AdminMeResponse(
        user_id=current_admin.id,
        clerk_user_id=current_admin.clerk_user_id,
        email=current_admin.email,
        display_name=current_admin.display_name,
        is_active=True,
    )


@router.post("/plans/assign", response_model=AdminPlanAssignResponse)
async def assign_plan_admin(
    payload: AdminPlanAssignRequest,
    request: Request,
    current_admin=Depends(get_current_admin_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    await _enforce_admin_rate_limit(request, user_id=current_admin.id, bucket="admin.plans.assign")
    normalized_plan_key = parse_plan_key_or_default(payload.plan_key, default="")
    if normalized_plan_key not in VALID_PLAN_KEYS:
        await write_admin_audit_log(
            pool,
            actor_user_id=current_admin.id,
            endpoint=request.url.path,
            http_method=request.method,
            action="plan_assign",
            outcome="failed",
            details={"reason": "invalid_plan_key"},
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid plan_key")

    try:
        async with pool.acquire() as conn:
            async with conn.transaction():
                plan_exists = await conn.fetchval(
                    "SELECT 1 FROM subscription_plans WHERE plan_key = $1",
                    normalized_plan_key,
                )
                if not plan_exists:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found")

                target_user_id = str(payload.target_user_id)
                target_exists = await conn.fetchval(
                    "SELECT 1 FROM users WHERE id = $1::uuid",
                    target_user_id,
                )
                if not target_exists:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")

                assigned = await conn.fetchrow(
                    """
                    INSERT INTO user_plan_assignments (
                        user_id,
                        plan_key,
                        source,
                        assigned_by,
                        note,
                        assigned_at,
                        updated_at
                    )
                    VALUES (
                        $1::uuid,
                        $2,
                        'manual_admin',
                        $3,
                        $4,
                        NOW(),
                        NOW()
                    )
                    ON CONFLICT (user_id)
                    DO UPDATE SET
                        plan_key = EXCLUDED.plan_key,
                        source = EXCLUDED.source,
                        assigned_by = EXCLUDED.assigned_by,
                        note = EXCLUDED.note,
                        updated_at = NOW()
                    RETURNING user_id, plan_key, source, updated_at
                    """,
                    target_user_id,
                    normalized_plan_key,
                    current_admin.id,
                    payload.note,
                )
                if assigned is None:
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Plan assignment failed",
                    )

                await write_admin_audit_log_with_connection(
                    conn,
                    actor_user_id=current_admin.id,
                    endpoint=request.url.path,
                    http_method=request.method,
                    action="plan_assign",
                    outcome="success",
                    target_user_id=target_user_id,
                    details={
                        "plan_key": normalized_plan_key,
                        "target_kind": "target_user_id",
                    },
                )
    except HTTPException as exc:
        await write_admin_audit_log(
            pool,
            actor_user_id=current_admin.id,
            endpoint=request.url.path,
            http_method=request.method,
            action="plan_assign",
            outcome="failed",
            details={
                "status_code": int(exc.status_code),
                "detail": str(exc.detail),
            },
        )
        raise

    return AdminPlanAssignResponse(
        user_id=str(assigned["user_id"]),
        plan_key=str(assigned["plan_key"]),
        source=str(assigned["source"]),
        updated_at=row_to_iso_str(assigned["updated_at"]) or "",
    )


@router.get("/audit-logs", response_model=AdminAuditLogListResponse)
async def list_admin_audit_logs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    outcome: str = Query(default="all", pattern="^(all|success|denied|failed)$"),
    action: str = Query(default="", max_length=120),
    current_admin=Depends(get_current_admin_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    await _enforce_admin_rate_limit(request, user_id=current_admin.id, bucket="admin.audit_logs.list")

    outcome_filter = str(outcome or "all").strip().lower()
    if outcome_filter not in VALID_AUDIT_OUTCOMES and outcome_filter != "all":
        outcome_filter = "all"
    action_filter = str(action or "").strip()

    async with pool.acquire() as conn:
        total = await conn.fetchval(
            """
            SELECT COUNT(*)::bigint
            FROM admin_audit_logs
            WHERE ($1 = 'all' OR outcome = $1)
              AND ($2 = '' OR action ILIKE ('%' || $2 || '%'))
            """,
            outcome_filter,
            action_filter,
        )
        rows = await conn.fetch(
            """
            SELECT
                id,
                occurred_at,
                actor_user_id,
                endpoint,
                http_method,
                action,
                outcome,
                target_user_id,
                details_json
            FROM admin_audit_logs
            WHERE ($1 = 'all' OR outcome = $1)
              AND ($2 = '' OR action ILIKE ('%' || $2 || '%'))
            ORDER BY id DESC
            LIMIT $3
            OFFSET $4
            """,
            outcome_filter,
            action_filter,
            int(limit),
            int(offset),
        )

    await write_admin_audit_log(
        pool,
        actor_user_id=current_admin.id,
        endpoint=request.url.path,
        http_method=request.method,
        action="audit_logs_read",
        outcome="success",
        details={
            "limit": int(limit),
            "offset": int(offset),
            "outcome": outcome_filter,
            "action_filter": action_filter,
        },
    )

    return AdminAuditLogListResponse(
        rows=[
            AdminAuditLogResponse(
                id=int(row["id"]),
                occurred_at=row_to_iso_str(row["occurred_at"]) or "",
                actor_user_id=str(row["actor_user_id"]) if row["actor_user_id"] is not None else None,
                endpoint=str(row["endpoint"]),
                http_method=str(row["http_method"]),
                action=str(row["action"]),
                outcome=str(row["outcome"]),
                target_user_id=str(row["target_user_id"]) if row["target_user_id"] is not None else None,
                details=parse_json_dict_lenient(row["details_json"]),
            )
            for row in rows
        ],
        total=int(total or 0),
        limit=int(limit),
        offset=int(offset),
    )
