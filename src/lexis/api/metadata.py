"""OpenAPI metadata: description, tags, license, operation IDs (ADR 0016).

Shown at /docs and /redoc, and committed in docs/api/openapi.json (the public contract).
"""

from typing import Any

from fastapi.routing import APIRoute

REPOSITORY_URL = "https://github.com/Lobosanplay/lexis"

DESCRIPTION = f"""\
Lexis runs bilingual (English/Spanish) NLP models behind an authenticated, observable API.

**Errors** use [RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457)
(`application/problem+json`) with a stable `code` to branch on; see the
[error catalogue]({REPOSITORY_URL}/blob/main/docs/features/errors.md).

**Request IDs**: every response has an `X-Request-ID` header (also in error bodies). Send your own
(`[A-Za-z0-9._-]{{1,128}}`) to correlate with your logs, and quote it when reporting a problem.

**Limits**: request bodies, texts per request and characters per text are bounded; the configured
values appear in each schema as `maxItems` / `maxLength`
([details]({REPOSITORY_URL}/blob/main/docs/features/input-limits.md)).

**Versioning**: the public API lives under `/v1`; probes stay at the root.
"""

# Every tag an operation uses must be declared here with a description (contract test).
TAGS: list[dict[str, Any]] = [
    {
        "name": "probes",
        "description": "Liveness and readiness for orchestrators (compose, Fly.io). Not versioned.",
    },
    {
        "name": "account",
        "description": "The calling API key. "
        "Every /v1 request needs `Authorization: Bearer lx_...`.",
    },
    {
        "name": "admin",
        "description": "Operator endpoints to manage API keys. Need `LEXIS_ADMIN_TOKEN` as a "
        "Bearer token; client API keys are rejected.",
    },
]

LICENSE: dict[str, str] = {"name": "MIT", "identifier": "MIT"}

EXTERNAL_DOCS: dict[str, str] = {"description": "Source and documentation", "url": REPOSITORY_URL}


def operation_id(route: APIRoute) -> str:
    """The endpoint function name: generated clients get `health()`, not `health_health_get()`.

    Function names must therefore be unique across the app (contract test).
    """
    return route.name
