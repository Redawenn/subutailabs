from __future__ import annotations

import json
from typing import Any, Dict, Optional

import asyncpg


def _normalize_short_text(raw: str, *, fallback: str, max_length: int = 256) -> str:
    text = str(raw or "").strip()
    if not text:
        return fallback
    if len(text) > max_length:
        return text[:max_length]
    return text


def _normalize_uuid_text(raw: Optional[str]) -> str:
    value = str(raw or "").strip()
    return value


def _normalize_details(payload: Optional[Dict[str, Any]]) -> str:
    return json.dumps(dict(payload or {}), ensure_ascii=True)


async def write_admin_audit_log_with_connection(
    conn: asyncpg.Connection,
    *,
    actor_user_id: Optional[str],
    endpoint: str,
    http_method: str,
    action: str,
    outcome: str,
    target_user_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO admin_audit_logs (
            actor_user_id,
            endpoint,
            http_method,
            action,
            outcome,
            target_user_id,
            details_json,
            occurred_at
        )
        VALUES (
            NULLIF($1, '')::uuid,
            $2,
            $3,
            $4,
            $5,
            NULLIF($6, '')::uuid,
            $7::jsonb,
            NOW()
        )
        """,
        _normalize_uuid_text(actor_user_id),
        _normalize_short_text(endpoint, fallback="unknown_endpoint"),
        _normalize_short_text(http_method.upper(), fallback="GET", max_length=32),
        _normalize_short_text(action, fallback="unknown_action"),
        _normalize_short_text(outcome, fallback="unknown_outcome", max_length=32),
        _normalize_uuid_text(target_user_id),
        _normalize_details(details),
    )


async def write_admin_audit_log(
    pool: asyncpg.Pool,
    *,
    actor_user_id: Optional[str],
    endpoint: str,
    http_method: str,
    action: str,
    outcome: str,
    target_user_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    try:
        async with pool.acquire() as conn:
            await write_admin_audit_log_with_connection(
                conn,
                actor_user_id=actor_user_id,
                endpoint=endpoint,
                http_method=http_method,
                action=action,
                outcome=outcome,
                target_user_id=target_user_id,
                details=details,
            )
    except Exception:
        # Audit write failures must not break the caller flow.
        return
