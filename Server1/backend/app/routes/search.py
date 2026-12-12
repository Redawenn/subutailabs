from typing import List

import asyncpg
from fastapi import APIRouter, Depends, Query

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import SearchResultResponse


router = APIRouter(prefix="/api/v1/search", tags=["search"])


def _like(value: str) -> str:
    return f"%{value.strip().lower()}%"


@router.get("", response_model=List[SearchResultResponse])
async def search_workspace(
    q: str = Query(default="", max_length=80),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    query = q.strip()
    if not query:
        return []
    pattern = _like(query)
    rows = await pool.fetch(
        """
        SELECT 'run' AS type, id::text AS id, run_name AS label,
               symbol || ' / ' || status AS description,
               '/runs/' || id::text AS href,
               created_at AS sort_at
        FROM runs
        WHERE user_id = $1::uuid
          AND (LOWER(run_name) LIKE $2 OR LOWER(symbol) LIKE $2 OR LOWER(status) LIKE $2 OR id::text LIKE $2)
        UNION ALL
        SELECT 'dataset' AS type, id::text AS id, name AS label,
               symbol || ' / ' || status AS description,
               '/datasets' AS href,
               updated_at AS sort_at
        FROM saved_datasets
        WHERE user_id = $1::uuid
          AND (LOWER(name) LIKE $2 OR LOWER(symbol) LIKE $2 OR LOWER(status) LIKE $2)
        UNION ALL
        SELECT 'feature_set' AS type, id::text AS id, name AS label,
               feature_mode || ' / ' || status AS description,
               '/features' AS href,
               updated_at AS sort_at
        FROM saved_feature_sets
        WHERE user_id = $1::uuid
          AND (LOWER(name) LIKE $2 OR LOWER(feature_mode) LIKE $2 OR LOWER(status) LIKE $2)
        UNION ALL
        SELECT 'model' AS type, id::text AS id, name AS label,
               model_type || ' / ' || objective AS description,
               '/models' AS href,
               updated_at AS sort_at
        FROM saved_models
        WHERE user_id = $1::uuid
          AND (LOWER(name) LIKE $2 OR LOWER(model_type) LIKE $2 OR LOWER(objective) LIKE $2 OR LOWER(status) LIKE $2)
        UNION ALL
        SELECT 'strategy' AS type, id::text AS id, name AS label,
               direction || ' / ' || status AS description,
               '/strategies/' || id::text AS href,
               updated_at AS sort_at
        FROM saved_strategies
        WHERE user_id = $1::uuid
          AND (LOWER(name) LIKE $2 OR LOWER(direction) LIKE $2 OR LOWER(status) LIKE $2)
        ORDER BY sort_at DESC
        LIMIT 12
        """,
        current_user.id,
        pattern,
    )
    return [
        SearchResultResponse(
            type=str(row["type"]),
            id=str(row["id"]),
            label=str(row["label"]),
            description=str(row["description"]),
            href=str(row["href"]),
        )
        for row in rows
    ]
