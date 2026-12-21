"""Authenticate `/admin` requests with `LEXIS_ADMIN_TOKEN` (issue #41, ADR 0022).

A separate scheme from client API keys: a client key never opens an admin route, and the admin
token is not an API key. Applied to the whole admin router, like `get_principal` on `/v1`.
"""

import hmac
from typing import Annotated, Literal

import structlog
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lexis.api.dependencies import SettingsDep
from lexis.api.errors import ADMIN_UNAUTHORIZED_DETAIL, UnauthorizedError

log = structlog.get_logger("lexis.admin")

_admin_bearer = HTTPBearer(
    scheme_name="AdminToken",
    description="The operator token from `LEXIS_ADMIN_TOKEN`: `Authorization: Bearer <token>`.",
    auto_error=False,
)


def _reject(reason: Literal["missing", "wrong_token"]) -> UnauthorizedError:
    log.info("admin_authentication_failed", reason=reason)
    return UnauthorizedError(ADMIN_UNAUTHORIZED_DETAIL)


async def require_admin(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_admin_bearer)],
) -> None:
    if credentials is None:
        raise _reject("missing")
    expected = settings.admin_token_secret().get_secret_value().encode()
    # Constant time over the bytes: `==` would reveal how many leading characters matched.
    if not hmac.compare_digest(credentials.credentials.encode(), expected):
        raise _reject("wrong_token")
