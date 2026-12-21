"""Enforce each API key's rate limit on `/v1` (issue #42, ADR 0023).

On the `/v1` router after authentication: a request without a valid key gets its 401 first and
counts against nothing. Every counted response carries `RateLimit-Policy` and `RateLimit`
(draft-ietf-httpapi-ratelimit-headers-12); a rejected one is a 429 with `Retry-After`.

Headers set on the injected `Response` are copied onto the endpoint's response by FastAPI. They
are lost if a later step fails (e.g. a 422) or if an endpoint returns a `Response` itself.
"""

from typing import Annotated

import structlog
from fastapi import Depends, Request, Response

from lexis.api.dependencies import SettingsDep
from lexis.api.errors import RateLimitedError
from lexis.auth.dependencies import PrincipalDep
from lexis.ratelimit.limiter import Decision, RateLimiter

log = structlog.get_logger("lexis.ratelimit")

POLICY = "default"  # one policy for now; a structured-field String, hence the quotes below


def rate_limit_headers(decision: Decision) -> dict[str, str]:
    # On a 429, `w` is the wait: the draft says Retry-After mustn't end before the window does.
    window = decision.retry_after_s if not decision.allowed else decision.window_s
    headers = {
        "RateLimit-Policy": f'"{POLICY}";q={decision.limit};w={decision.window_s}',
        "RateLimit": f'"{POLICY}";a={decision.remaining};w={window}',
    }
    if not decision.allowed:
        headers["Retry-After"] = str(decision.retry_after_s)
    return headers


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.rate_limiter  # built by create_app
    return limiter


async def enforce_rate_limit(
    principal: PrincipalDep,
    settings: SettingsDep,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    response: Response,
) -> None:
    limit = principal.rate_limit or settings.rate_limit_requests
    decision = await limiter.hit(
        principal.public_id, limit=limit, window_s=settings.rate_limit_window_s
    )
    if decision is None:  # Redis unavailable: serve the request (fail open; already logged)
        return
    headers = rate_limit_headers(decision)
    if not decision.allowed:
        log.info("rate_limited", limit=limit, retry_after_s=decision.retry_after_s)
        raise RateLimitedError(
            f"Rate limit exceeded: {limit} requests per {settings.rate_limit_window_s} s. "
            f"Retry after {decision.retry_after_s} s.",
            headers=headers,
        )
    response.headers.update(headers)
