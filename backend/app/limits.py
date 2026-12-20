"""Rate limits for the public demo (slowapi): uploads and questions cost model calls, so they get tighter limits.

Counters are kept in memory, per instance. The demo runs one or two instances, which bounds the total well enough
for a demo; the daily spend cap (`budget.py`) is the hard limit on cost.
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded

from backend.app.settings import get_settings


def client_ip(request: Request) -> str:
    """The caller's address. Behind N trusted proxies the client is the Nth entry from the right of
    X-Forwarded-For; entries further left are whatever the client chose to send and are ignored.
    """
    hops = get_settings().trusted_proxy_hops
    if hops > 0:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if len(forwarded) >= hops:
            return forwarded[-hops]
    return request.client.host if request.client else "unknown"


def build_limiter() -> Limiter:
    settings = get_settings()
    # headers_enabled would require every limited endpoint to take a `response` argument; the 429 handler sets
    # Retry-After itself instead.
    return Limiter(key_func=client_ip, default_limits=[settings.rate_limit_default])


async def rate_limited(request: Request, exc: Exception) -> JSONResponse:
    detail, retry_after = "rate limit", 60
    if isinstance(exc, RateLimitExceeded):
        detail = exc.detail
        if exc.limit is not None:
            retry_after = int(exc.limit.limit.get_expiry())  # the window length: an upper bound on the wait
    return JSONResponse(
        status_code=429,
        headers={"Retry-After": str(retry_after)},
        content={
            "error": "rate_limited",
            "message": f"Too many requests from your address ({detail}). Please wait a little and try again.",
        },
    )


# One limiter for the app; routes decorate with it and main.py installs it.
LIMITER = build_limiter()
