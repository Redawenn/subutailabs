import asyncpg
from fastapi import HTTPException, status


async def ensure_run_exists_and_owned_or_404_403(
    conn: asyncpg.Connection,
    run_id: str,
    user_id: str,
) -> asyncpg.Record:
    run_row = await conn.fetchrow(
        """
        SELECT id, user_id, status
        FROM runs
        WHERE id = $1::uuid
        """,
        run_id,
    )
    if run_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    if str(run_row["user_id"]) != str(user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This run does not belong to you")
    return run_row

