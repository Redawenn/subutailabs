import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Dict

def _safe_b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _safe_b64decode(raw: str) -> bytes:
    text = str(raw or "").strip()
    padding = "=" * ((4 - (len(text) % 4)) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def issue_stream_token(
    *,
    secret: str,
    user_id: str,
    run_id: str,
    ttl_seconds: int,
) -> Dict[str, str]:
    now_ts = int(time.time())
    exp_ts = now_ts + int(max(1, ttl_seconds))
    payload = {
        "uid": str(user_id),
        "rid": str(run_id),
        "iat": now_ts,
        "exp": exp_ts,
        "nonce": secrets.token_urlsafe(12),
    }
    payload_json = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    payload_token = _safe_b64encode(payload_json)
    sig = hmac.new(secret.encode("utf-8"), payload_token.encode("utf-8"), hashlib.sha256).hexdigest()
    token = f"{payload_token}.{sig}"
    expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"token": token, "expires_at": expires_at}


def verify_stream_token(*, token: str, secret: str) -> Dict[str, str]:
    raw = str(token or "").strip()
    if not raw:
        raise ValueError("stream token is empty")

    parts = raw.split(".", 1)
    if len(parts) != 2:
        raise ValueError("stream token format is invalid")

    payload_token, given_sig = parts[0], parts[1]
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        payload_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(given_sig, expected_sig):
        raise ValueError("stream token signature is invalid")

    try:
        payload_raw = _safe_b64decode(payload_token)
        payload = json.loads(payload_raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("stream token could not be parsed") from exc

    if not isinstance(payload, dict):
        raise ValueError("stream token payload is invalid")

    uid = str(payload.get("uid") or "").strip()
    rid = str(payload.get("rid") or "").strip()
    exp = int(payload.get("exp") or 0)
    if not uid or not rid or exp <= 0:
        raise ValueError("stream token payload is incomplete")

    now_ts = int(time.time())
    if exp <= now_ts:
        raise ValueError("stream token has expired")

    return {"user_id": uid, "run_id": rid, "exp": str(exp)}
