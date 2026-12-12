import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import asyncpg
from fastapi import HTTPException, status


DEFAULT_IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


@dataclass(frozen=True)
class IdempotencyDecision:
    action: str
    response_payload: Optional[Dict[str, Any]] = None
    response_status_code: Optional[int] = None


def normalize_idempotency_key(raw_key: Optional[str]) -> Optional[str]:
    key = str(raw_key or "").strip()
    if not key:
        return None
    if not _IDEMPOTENCY_KEY_RE.fullmatch(key):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Idempotency-Key format invalid",
        )
    return key


def build_request_hash(payload: Dict[str, Any]) -> str:
    serialized = json.dumps(
        dict(payload or {}),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _parse_json_dict(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except Exception:
            return {}
        if isinstance(parsed, dict):
            return dict(parsed)
        return {}
    return {}


async def check_or_begin_idempotent_request(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    endpoint: str,
    idempotency_key: str,
    request_hash: str,
    ttl_seconds: int = DEFAULT_IDEMPOTENCY_TTL_SECONDS,
) -> IdempotencyDecision:
    ttl = max(60, int(ttl_seconds))
    for _ in range(2):
        await conn.execute(
            """
            DELETE FROM idempotency_keys
            WHERE user_id = $1::uuid
              AND endpoint = $2
              AND idempotency_key = $3
              AND expires_at <= NOW()
            """,
            user_id,
            endpoint,
            idempotency_key,
        )

        inserted_id = await conn.fetchval(
            """
            INSERT INTO idempotency_keys (
                user_id,
                endpoint,
                idempotency_key,
                request_hash,
                status,
                expires_at,
                created_at,
                updated_at
            )
            VALUES (
                $1::uuid,
                $2,
                $3,
                $4,
                'in_progress',
                NOW() + ($5::double precision * INTERVAL '1 second'),
                NOW(),
                NOW()
            )
            ON CONFLICT (user_id, endpoint, idempotency_key) DO NOTHING
            RETURNING id
            """,
            user_id,
            endpoint,
            idempotency_key,
            request_hash,
            float(ttl),
        )
        if inserted_id is not None:
            return IdempotencyDecision(action="execute")

        row = await conn.fetchrow(
            """
            SELECT
                request_hash,
                status,
                response_json,
                response_status_code,
                expires_at
            FROM idempotency_keys
            WHERE user_id = $1::uuid
              AND endpoint = $2
              AND idempotency_key = $3
            FOR UPDATE
            """,
            user_id,
            endpoint,
            idempotency_key,
        )
        if row is None:
            continue

        expires_at = row["expires_at"]
        if isinstance(expires_at, datetime):
            now_utc = datetime.now(timezone.utc)
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now_utc:
                await conn.execute(
                    """
                    DELETE FROM idempotency_keys
                    WHERE user_id = $1::uuid
                      AND endpoint = $2
                      AND idempotency_key = $3
                    """,
                    user_id,
                    endpoint,
                    idempotency_key,
                )
                continue

        existing_hash = str(row["request_hash"] or "").strip()
        if existing_hash != str(request_hash or "").strip():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "IDEMPOTENCY_KEY_REUSE_MISMATCH",
                    "message": "Idempotency-Key already used with a different request payload.",
                },
            )

        existing_status = str(row["status"] or "").strip().lower()
        if existing_status == "completed":
            response_payload = _parse_json_dict(row["response_json"])
            response_status_code = int(row["response_status_code"] or 201)
            return IdempotencyDecision(
                action="replay",
                response_payload=response_payload,
                response_status_code=response_status_code,
            )

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "IDEMPOTENCY_KEY_IN_PROGRESS",
                "message": "A request with this Idempotency-Key is currently in progress.",
            },
            headers={"Retry-After": "1"},
        )

    return IdempotencyDecision(action="execute")


async def finalize_idempotent_request(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    endpoint: str,
    idempotency_key: str,
    request_hash: str,
    response_payload: Dict[str, Any],
    response_status_code: int,
) -> None:
    await conn.execute(
        """
        UPDATE idempotency_keys
        SET status = 'completed',
            response_json = $5::jsonb,
            response_status_code = $6,
            updated_at = NOW()
        WHERE user_id = $1::uuid
          AND endpoint = $2
          AND idempotency_key = $3
          AND request_hash = $4
        """,
        user_id,
        endpoint,
        idempotency_key,
        request_hash,
        json.dumps(dict(response_payload or {}), ensure_ascii=True),
        int(response_status_code),
    )
