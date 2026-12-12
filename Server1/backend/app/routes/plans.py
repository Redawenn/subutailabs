from __future__ import annotations

from typing import Any, Dict, List

import asyncpg
from fastapi import APIRouter, Depends

from ..database import get_db_pool
from ..models import PublicPlanResponse
from ..utils.json_utils import parse_json_dict_lenient


router = APIRouter(prefix="/api/v1/plans", tags=["plans"])


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return int(default)


def _build_highlights(limits: Dict[str, Any]) -> List[str]:
    max_parallel = _as_int(limits.get("max_parallel_runs"), 0)
    max_datasets = _as_int(limits.get("max_datasets"), 0)
    monthly_runs = _as_int(limits.get("monthly_run_limit"), 0)
    export_tier = str(limits.get("export_tier") or "").strip().lower()
    hyperparam_tier = str(limits.get("hyperparam_tier") or "").strip().lower()

    export_label = {
        "none": "No artifact export",
        "summary": "Summary export",
        "full": "Full artifact export",
    }.get(export_tier, "Export by plan")
    hyperparam_label = {
        "preset_only": "Preset model profiles",
        "editable": "Custom hyperparameters",
    }.get(hyperparam_tier, "Model controls by plan")

    return [
        f"{max_parallel} parallel runs",
        f"{monthly_runs} monthly runs",
        f"{max_datasets} dataset slots",
        export_label,
        hyperparam_label,
    ]


@router.get("/public", response_model=List[PublicPlanResponse])
async def list_public_plans(
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    rows = await pool.fetch(
        """
        SELECT
            plan_key,
            display_name,
            description,
            sort_order,
            limits_json
        FROM subscription_plans
        WHERE is_public = TRUE
        ORDER BY sort_order ASC
        """
    )
    out: List[PublicPlanResponse] = []
    for row in rows:
        limits = parse_json_dict_lenient(row["limits_json"])
        out.append(
            PublicPlanResponse(
                plan_key=str(row["plan_key"]),
                display_name=str(row["display_name"]),
                description=str(row["description"]),
                sort_order=int(row["sort_order"] or 0),
                highlights=_build_highlights(limits),
            )
        )
    return out

