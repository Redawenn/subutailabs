from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Mapping, Sequence

import jwt
from fastapi import HTTPException, status
from jwt import InvalidTokenError, PyJWKClient


REQUIRED_CLAIMS = ("sub", "exp", "iat", "nbf")
ALLOWED_ALGORITHMS = ("RS256",)
# Clerk tokens are short-lived; tolerance (seconds) for small clock differences between the
# server and Clerk and for requests arriving at the expiry boundary. exp/nbf/iat are accepted
# with this much skew; it is not a fix on its own but works together with frontend retries.
CLOCK_SKEW_LEEWAY_SECONDS = 30


@dataclass(frozen=True)
class VerifiedClerkClaims:
    clerk_user_id: str
    email: str | None
    display_name: str | None
    claims: Mapping[str, Any]


def _normalize_optional_string(raw: Any) -> str | None:
    text = str(raw or "").strip()
    return text or None


def _extract_display_name(claims: Mapping[str, Any]) -> str | None:
    name = _normalize_optional_string(claims.get("name"))
    if name:
        return name

    username = _normalize_optional_string(claims.get("username"))
    if username:
        return username

    given_name = _normalize_optional_string(claims.get("given_name"))
    family_name = _normalize_optional_string(claims.get("family_name"))
    if given_name and family_name:
        return f"{given_name} {family_name}"
    return given_name or family_name


@lru_cache(maxsize=8)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url)


def verify_clerk_session_token(
    *,
    token: str,
    jwks_url: str,
    issuer: str,
    audience: Sequence[str],
    authorized_parties: Sequence[str],
) -> VerifiedClerkClaims:
    try:
        signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
        decode_kwargs: dict[str, Any] = {
            "jwt": token,
            "key": signing_key,
            "algorithms": list(ALLOWED_ALGORITHMS),
            "issuer": issuer,
            "leeway": CLOCK_SKEW_LEEWAY_SECONDS,
            "options": {
                "require": list(REQUIRED_CLAIMS),
                "verify_aud": bool(audience),
            },
        }
        if audience:
            decode_kwargs["audience"] = list(audience)
        claims = jwt.decode(**decode_kwargs)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid Clerk session token: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Clerk token could not be verified: {exc}",
        ) from exc

    clerk_user_id = _normalize_optional_string(claims.get("sub"))
    if not clerk_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Clerk token is missing the sub claim",
        )

    if authorized_parties:
        azp = _normalize_optional_string(claims.get("azp"))
        if not azp or azp not in set(authorized_parties):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Clerk token azp claim is not allowed",
            )

    email = _normalize_optional_string(claims.get("email"))
    display_name = _extract_display_name(claims)
    return VerifiedClerkClaims(
        clerk_user_id=clerk_user_id,
        email=email,
        display_name=display_name,
        claims=claims,
    )
