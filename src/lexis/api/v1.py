"""Public API, version 1 (ADR 0010). Model endpoints arrive in M4 (`/v1/classify/...`).

Every route under this router requires an API key: the dependency is on the router, so an
endpoint can't forget it (ADR 0021; checked on the published schema by a contract test). The
key's rate limit applies the same way, after authentication (ADR 0023).

Routes declare their **full path** (`/v1/me`), and routers here have no `prefix`: with a prefix,
FastAPI 0.168 exposes only the relative path in `scope["route"]`, and access logs would record
`/me` (tests/unit/test_route_templates.py).
"""

from fastapi import APIRouter, Depends

from lexis.api import me
from lexis.api.errors import AUTH_ERROR_RESPONSES, RATE_LIMIT_ERROR_RESPONSES
from lexis.auth.dependencies import get_principal
from lexis.ratelimit.dependencies import enforce_rate_limit

# Input errors (413/422) are documented per router, on routers whose routes take input (M4):
# `GET /v1/me` can't return them.
# Listed in order; enforce_rate_limit depends on get_principal anyway (resolved once per request).
router = APIRouter(
    dependencies=[Depends(get_principal), Depends(enforce_rate_limit)],
    responses={**AUTH_ERROR_RESPONSES, **RATE_LIMIT_ERROR_RESPONSES},
)
router.include_router(me.router)
