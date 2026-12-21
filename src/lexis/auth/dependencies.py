"""Authenticate `/v1` requests with an API key (issue #40, ADR 0021).

Applied to the whole `/v1` router, so every endpoint there is protected without opting in.
Endpoints that need to know the caller declare `principal: PrincipalDep`; FastAPI caches the
result per request, so the key is looked up once.

Every failure raises the same `UnauthorizedError`: a client can't tell a revoked key from an
unknown or malformed one. The reason is logged (`authentication_failed`, `reason=...`), never
the key.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import structlog
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lexis.api.dependencies import SettingsDep
from lexis.api.errors import UnauthorizedError
from lexis.auth.keys import parse_key, verify
from lexis.auth.repository import ApiKeyRepository
from lexis.db.session import SessionDep

log = structlog.get_logger("lexis.auth")

# auto_error=False: a missing or non-Bearer header returns None, and we answer with our own
# 401 Problem Details instead of FastAPI's. Also declares the scheme in OpenAPI ("Authorize").
_bearer = HTTPBearer(
    scheme_name="ApiKey",
    bearerFormat="lx_<public id>_<secret>",
    description="A Lexis API key: `Authorization: Bearer lx_...`.",
    auto_error=False,
)

FailureReason = Literal["missing", "malformed", "unknown", "wrong_secret", "revoked"]


@dataclass(frozen=True)
class Principal:
    """The authenticated API key behind a request. Never holds the secret."""

    key_id: int  # internal row id: for usage records, never shown to clients
    public_id: str
    name: str
    created_at: datetime
    last_used_at: datetime | None
    rate_limit: int | None  # requests per window; None = the default from settings (ADR 0023)
    monthly_quota: int | None  # texts per UTC month; None = the default from settings (ADR 0024)


def _reject(reason: FailureReason) -> UnauthorizedError:
    log.info("authentication_failed", reason=reason)
    return UnauthorizedError()


async def get_principal(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:  # no header, or another scheme (scheme match is case-insensitive)
        raise _reject("missing")
    key = parse_key(credentials.credentials)  # format + checksum, no database
    if key is None:
        raise _reject("malformed")

    stored = await ApiKeyRepository(session).by_public_id(key.public_id)
    if stored is None:
        raise _reject("unknown")
    if not verify(settings.api_key_pepper_secret(), key, stored.secret_hash):
        raise _reject("wrong_secret")
    if stored.revoked_at is not None:
        raise _reject("revoked")

    # Every log line of this request (including the access log) carries the key's public id.
    structlog.contextvars.bind_contextvars(api_key_id=stored.public_id)

    last_used_at = stored.last_used_at
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.api_key_last_used_interval_s)
    # Checked here first, on the row already loaded: most requests issue no UPDATE at all.
    if last_used_at is None or last_used_at < cutoff:
        touched = await ApiKeyRepository(session).touch_last_used(stored.id, cutoff=cutoff)
        await session.commit()  # its own short transaction, before the endpoint runs
        last_used_at = touched or last_used_at

    return Principal(
        key_id=stored.id,
        public_id=stored.public_id,
        name=stored.name,
        created_at=stored.created_at,
        last_used_at=last_used_at,
        rate_limit=stored.rate_limit,
        monthly_quota=stored.monthly_quota,
    )


PrincipalDep = Annotated[Principal, Depends(get_principal)]
