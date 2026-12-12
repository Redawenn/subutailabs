from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..database import get_db_pool
from ..dependencies import get_settings
from ..services.entitlements import parse_plan_key_or_default


router = APIRouter(prefix="/api/v1/stripe", tags=["stripe"])
SUPPORTED_ASSIGNMENT_EVENTS = {
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
    "checkout.session.completed",
}


def _parse_stripe_signature_header(raw_header: str) -> tuple[int, list[str]]:
    timestamp = None
    signatures: list[str] = []
    for chunk in str(raw_header or "").split(","):
        key, sep, value = chunk.partition("=")
        if not sep:
            continue
        k = str(key).strip()
        v = str(value).strip()
        if k == "t":
            try:
                timestamp = int(v)
            except Exception:
                timestamp = None
        elif k == "v1" and v:
            signatures.append(v)
    if timestamp is None or not signatures:
        raise ValueError("Invalid Stripe-Signature header")
    return int(timestamp), signatures


def _verify_stripe_signature(
    *,
    payload_bytes: bytes,
    signature_header: str,
    secret: str,
    tolerance_seconds: int,
) -> None:
    ts, signatures = _parse_stripe_signature_header(signature_header)
    now_ts = int(time.time())
    if abs(now_ts - int(ts)) > int(tolerance_seconds):
        raise ValueError("Stripe signature timestamp outside tolerance")

    signed_payload = f"{ts}.".encode("utf-8") + payload_bytes
    expected = hmac.new(
        key=str(secret).encode("utf-8"),
        msg=signed_payload,
        digestmod=hashlib.sha256,
    ).hexdigest()
    if not any(hmac.compare_digest(expected, str(sig).strip()) for sig in signatures):
        raise ValueError("Stripe signature verification failed")


def _extract_assignment_target(payload: Dict[str, Any]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    data_object = (
        payload.get("data", {}).get("object", {})
        if isinstance(payload.get("data"), dict)
        else {}
    )
    if not isinstance(data_object, dict):
        data_object = {}
    metadata = data_object.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}

    plan_key = parse_plan_key_or_default(str(metadata.get("plan_key") or ""), default="")
    user_id = str(metadata.get("user_id") or "").strip() or None
    clerk_user_id = str(metadata.get("clerk_user_id") or "").strip() or None
    return plan_key or None, user_id, clerk_user_id


async def _resolve_user_id_for_assignment(
    conn: asyncpg.Connection,
    *,
    user_id: Optional[str],
    clerk_user_id: Optional[str],
) -> Optional[str]:
    if user_id:
        row = await conn.fetchrow("SELECT id FROM users WHERE id = $1::uuid", user_id)
        if row is not None:
            return str(row["id"])
    if clerk_user_id:
        row = await conn.fetchrow("SELECT id FROM users WHERE clerk_user_id = $1", clerk_user_id)
        if row is not None:
            return str(row["id"])
    return None


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
    settings=Depends(get_settings),
):
    secret = str(getattr(settings, "stripe_webhook_secret", "") or "").strip()
    if not secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="STRIPE_WEBHOOK_SECRET not configured")

    signature_header = str(request.headers.get("Stripe-Signature") or "").strip()
    if not signature_header:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe-Signature header missing")

    payload_bytes = await request.body()
    try:
        _verify_stripe_signature(
            payload_bytes=payload_bytes,
            signature_header=signature_header,
            secret=secret,
            tolerance_seconds=int(getattr(settings, "stripe_webhook_tolerance_seconds", 300)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid event payload")

    event_id = str(payload.get("id") or "").strip()
    event_type = str(payload.get("type") or "").strip()
    if not event_id or not event_type:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Event id/type missing")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO stripe_webhook_events (
                stripe_event_id,
                event_type,
                livemode,
                payload_json,
                process_status,
                received_at
            )
            VALUES (
                $1,
                $2,
                $3,
                $4::jsonb,
                'received',
                NOW()
            )
            ON CONFLICT (stripe_event_id) DO NOTHING
            RETURNING id
            """,
            event_id,
            event_type,
            payload.get("livemode"),
            json.dumps(payload, ensure_ascii=True),
        )
        if row is None:
            return {"status": "duplicate", "event_id": event_id}

        process_status = "ignored"
        process_error = None
        try:
            if event_type in SUPPORTED_ASSIGNMENT_EVENTS:
                plan_key, user_id_raw, clerk_user_id = _extract_assignment_target(payload)
                if plan_key in {"free", "starter", "pro", "enterprise"}:
                    resolved_user_id = await _resolve_user_id_for_assignment(
                        conn,
                        user_id=user_id_raw,
                        clerk_user_id=clerk_user_id,
                    )
                    if resolved_user_id:
                        plan_exists = await conn.fetchval(
                            "SELECT 1 FROM subscription_plans WHERE plan_key = $1",
                            plan_key,
                        )
                        if plan_exists:
                            await conn.execute(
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
                                    'stripe_webhook',
                                    'stripe',
                                    $3,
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
                                """,
                                resolved_user_id,
                                plan_key,
                                f"Stripe event {event_id}",
                            )
                            process_status = "processed"
                        else:
                            process_status = "ignored"
                    else:
                        process_status = "ignored"
                else:
                    process_status = "ignored"
            else:
                process_status = "ignored"
        except Exception as exc:
            process_status = "failed"
            process_error = str(exc)

        await conn.execute(
            """
            UPDATE stripe_webhook_events
            SET process_status = $2,
                process_error = $3,
                processed_at = NOW()
            WHERE stripe_event_id = $1
            """,
            event_id,
            process_status,
            process_error,
        )

    return {"status": process_status, "event_id": event_id}

