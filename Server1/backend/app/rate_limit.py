import asyncio
import math
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request, status


_RATE_KEY_SAFE_RE = re.compile(r"[^A-Za-z0-9:._-]+")


def _safe_rate_key(value: str) -> str:
    raw = str(value or "").strip()
    cleaned = _RATE_KEY_SAFE_RE.sub("_", raw)
    if not cleaned:
        return "unknown"
    if len(cleaned) > 160:
        return cleaned[:160]
    return cleaned


def extract_client_ip(request: Request) -> str:
    x_forwarded_for = str(request.headers.get("x-forwarded-for") or "").strip()
    if x_forwarded_for:
        first = x_forwarded_for.split(",")[0].strip()
        if first:
            return first

    x_real_ip = str(request.headers.get("x-real-ip") or "").strip()
    if x_real_ip:
        return x_real_ip

    if request.client is not None and request.client.host:
        return str(request.client.host).strip()
    return "unknown"


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    retry_after_seconds: int
    remaining: int


class InMemorySlidingWindowRateLimiter:
    def __init__(self, *, max_entries: int = 50000):
        self._max_entries = max(1000, int(max_entries))
        self._entries: Dict[str, Deque[float]] = {}
        self._lock = asyncio.Lock()

    async def allow(
        self,
        *,
        bucket: str,
        actor: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        limit_int = int(limit)
        window_int = int(window_seconds)
        if limit_int <= 0 or window_int <= 0:
            return RateLimitResult(allowed=True, retry_after_seconds=0, remaining=0)

        key = f"{_safe_rate_key(bucket)}:{_safe_rate_key(actor)}"
        now = time.monotonic()
        cutoff = now - float(window_int)

        async with self._lock:
            queue = self._entries.get(key)
            if queue is None:
                queue = deque()
                self._entries[key] = queue

            while queue and queue[0] <= cutoff:
                queue.popleft()

            if len(queue) >= limit_int:
                oldest = queue[0]
                retry_after = max(1, int(math.ceil(float(window_int) - (now - oldest))))
                return RateLimitResult(
                    allowed=False,
                    retry_after_seconds=retry_after,
                    remaining=0,
                )

            queue.append(now)
            remaining = max(0, limit_int - len(queue))

            if len(self._entries) > self._max_entries:
                self._prune_locked(now=now, window_seconds=window_int)

        return RateLimitResult(
            allowed=True,
            retry_after_seconds=0,
            remaining=remaining,
        )

    def _prune_locked(self, *, now: float, window_seconds: int) -> None:
        cutoff = now - float(max(1, int(window_seconds)))
        empty_keys = []
        for key, queue in self._entries.items():
            while queue and queue[0] <= cutoff:
                queue.popleft()
            if not queue:
                empty_keys.append(key)
        for key in empty_keys:
            self._entries.pop(key, None)


async def enforce_rate_limit(
    request: Request,
    *,
    bucket: str,
    actor: str,
    limit: int,
    window_seconds: int,
) -> None:
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return

    result = await limiter.allow(
        bucket=bucket,
        actor=actor,
        limit=int(limit),
        window_seconds=int(window_seconds),
    )
    if result.allowed:
        return

    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "code": "RATE_LIMIT_EXCEEDED",
            "message": "Too many requests. Please retry later.",
            "retry_after_seconds": int(result.retry_after_seconds),
        },
        headers={
            "Retry-After": str(int(result.retry_after_seconds)),
            "X-RateLimit-Limit": str(int(limit)),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(int(result.retry_after_seconds)),
        },
    )
