from typing import List

import asyncpg
from fastapi import APIRouter, Depends, Query

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import NotificationResponse
from ..repositories import row_to_iso_str


router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _row_to_response(row: asyncpg.Record) -> NotificationResponse:
    return NotificationResponse(
        id=int(row["id"]),
        run_id=str(row["run_id"]) if row["run_id"] is not None else None,
        type=str(row["type"]),
        title=str(row["title"]),
        message=str(row["message"]),
        read_at=row_to_iso_str(row["read_at"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
    )


@router.get("", response_model=List[NotificationResponse])
async def list_notifications(
    limit: int = Query(default=20, ge=1, le=100),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT id, run_id, type, title, message, read_at, created_at
        FROM notifications
        WHERE user_id = $1::uuid
        ORDER BY created_at DESC
        LIMIT $2
        """,
        current_user.id,
        limit,
    )
    return [_row_to_response(row) for row in rows]
