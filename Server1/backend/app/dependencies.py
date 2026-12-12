import uuid
from dataclasses import dataclass
from typing import Optional

import asyncpg
from fastapi import Depends, Header, HTTPException, Request, status

from .admin_audit import write_admin_audit_log
from .clerk_auth import VerifiedClerkClaims, verify_clerk_session_token
from .database import get_db_pool


@dataclass(frozen=True)
class CurrentUser:
    id: str
    clerk_user_id: str
    email: str | None
    display_name: str | None


def _extract_bearer_token(auth_header: Optional[str]) -> str:
    if not auth_header:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authorization is required")
    prefix = "bearer "
    if not auth_header.lower().startswith(prefix):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token is required")
    token = auth_header[len(prefix) :].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token must not be empty")
    return token


def get_settings(request: Request):
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Settings are not ready")
    return settings


async def _resolve_or_create_current_user(*, pool: asyncpg.Pool, claims: VerifiedClerkClaims) -> CurrentUser:
    row = await pool.fetchrow(
        """
        INSERT INTO users (id, clerk_user_id, email, display_name, created_at, updated_at)
        VALUES ($1::uuid, $2, $3, $4, NOW(), NOW())
        ON CONFLICT (clerk_user_id)
        DO UPDATE SET
            email = COALESCE(EXCLUDED.email, users.email),
            display_name = COALESCE(EXCLUDED.display_name, users.display_name),
            updated_at = NOW()
        RETURNING id, clerk_user_id, email, display_name
        """,
        str(uuid.uuid4()),
        claims.clerk_user_id,
        claims.email,
        claims.display_name,
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="User record could not be created",
        )

    await pool.execute(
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
            'free',
            'default',
            NULL,
            'Auto-assigned at first authentication.',
            NOW(),
            NOW()
        )
        ON CONFLICT (user_id) DO NOTHING
        """,
        str(row["id"]),
    )

    return CurrentUser(
        id=str(row["id"]),
        clerk_user_id=str(row["clerk_user_id"]),
        email=str(row["email"]) if row["email"] is not None else None,
        display_name=str(row["display_name"]) if row["display_name"] is not None else None,
    )


async def get_current_user(
    authorization: Optional[str] = Header(default=None),
    pool: asyncpg.Pool = Depends(get_db_pool),
    settings=Depends(get_settings),
) -> CurrentUser:
    token = _extract_bearer_token(authorization)
    claims = verify_clerk_session_token(
        token=token,
        jwks_url=settings.clerk_jwks_url,
        issuer=settings.clerk_jwt_issuer,
        audience=settings.clerk_jwt_audience,
        authorized_parties=settings.clerk_authorized_parties,
    )
    return await _resolve_or_create_current_user(pool=pool, claims=claims)


async def get_current_admin_user(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    pool: asyncpg.Pool = Depends(get_db_pool),
    settings=Depends(get_settings),
) -> CurrentUser:
    current_user: CurrentUser | None = None
    denied_reason = "admin_membership_required"

    try:
        token = _extract_bearer_token(authorization)
        claims = verify_clerk_session_token(
            token=token,
            jwks_url=settings.clerk_jwks_url,
            issuer=settings.clerk_jwt_issuer,
            audience=settings.clerk_jwt_audience,
            authorized_parties=settings.clerk_authorized_parties,
        )
        current_user = await _resolve_or_create_current_user(pool=pool, claims=claims)
    except HTTPException as exc:
        denied_reason = f"auth_http_{int(exc.status_code)}"
    except Exception:
        denied_reason = "auth_exception"

    if current_user is None:
        await write_admin_audit_log(
            pool,
            actor_user_id=None,
            endpoint=request.url.path,
            http_method=request.method,
            action="admin_access",
            outcome="denied",
            details={
                "reason": denied_reason,
            },
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    is_active_admin = await pool.fetchval(
        """
        SELECT is_active
        FROM admin_users
        WHERE user_id = $1::uuid
        """,
        current_user.id,
    )
    if bool(is_active_admin):
        return current_user

    await write_admin_audit_log(
        pool,
        actor_user_id=current_user.id,
        endpoint=request.url.path,
        http_method=request.method,
        action="admin_access",
        outcome="denied",
        details={
            "reason": "admin_membership_required",
        },
    )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
