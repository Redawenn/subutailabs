from __future__ import annotations

from typing import Dict

import asyncpg
from fastapi import APIRouter, Depends

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import EntitlementMeResponse
from ..services.entitlements import (
    current_utc_period,
    monthly_remaining,
    resolve_entitlement_context,
)


router = APIRouter(prefix="/api/v1/entitlements", tags=["entitlements"])


def _build_remaining(ctx) -> Dict[str, int]:
    return {
        "monthly_runs": monthly_remaining(
            ctx,
            limit_key="monthly_run_limit",
            metric="runs",
        ),
        "monthly_optimizer_trials": monthly_remaining(
            ctx,
            limit_key="monthly_optimizer_trials",
            metric="optimizer_trials",
        ),
    }


@router.get("/me", response_model=EntitlementMeResponse)
async def get_my_entitlements(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=False)

    return EntitlementMeResponse(
        user_id=current_user.id,
        plan_key=ctx.plan_key,
        plan_name=ctx.plan_name,
        limits=dict(ctx.limits),
        capabilities=dict(ctx.capabilities),
        monthly_usage={key: int(value) for key, value in dict(ctx.monthly_usage).items()},
        remaining=_build_remaining(ctx),
        current_period_utc=ctx.current_period_utc or current_utc_period(),
    )
