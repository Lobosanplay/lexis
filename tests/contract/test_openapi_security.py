"""Every /v1 operation requires an API key, every /admin one the admin token (ADR 0021, 0022).

New /v1 endpoints are covered automatically: the dependency sits on the router, and this test
fails if an operation ever appears without the security requirement or its 401 response.
"""

from typing import Any

import pytest
from fastapi import params

from lexis.api import admin_keys, v1
from lexis.api.contract import contract_schema
from lexis.auth.admin import require_admin
from lexis.auth.dependencies import get_principal
from lexis.ratelimit.dependencies import enforce_rate_limit

Schema = dict[str, Any]


@pytest.fixture(scope="module")
def schema() -> Schema:
    return contract_schema()


def _operations(schema: Schema, prefix: str) -> list[tuple[str, str, Schema]]:
    return [
        (path, method, operation)
        for path, methods in schema["paths"].items()
        if path.startswith(prefix)
        for method, operation in methods.items()
    ]


def test_the_bearer_scheme_is_declared(schema: Schema) -> None:
    scheme = schema["components"]["securitySchemes"]["ApiKey"]

    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    assert "lx_" in scheme["bearerFormat"]


def test_every_v1_operation_requires_the_key_and_documents_401(schema: Schema) -> None:
    operations = _operations(schema, "/v1/")
    assert operations, "no /v1 operations found"

    for path, method, operation in operations:
        where = f"{method.upper()} {path}"
        assert operation.get("security") == [{"ApiKey": []}], f"{where}: not authenticated"
        assert "401" in operation["responses"], f"{where}: 401 not documented"


def test_the_v1_router_itself_requires_the_key() -> None:
    # Not only the endpoints that use PrincipalDep: a /v1 endpoint that doesn't need the caller
    # (e.g. listing models) must be protected too, and the schema test can't see that case.
    dependencies = [d.dependency for d in v1.router.dependencies if isinstance(d, params.Depends)]
    assert get_principal in dependencies


def test_probes_stay_open(schema: Schema) -> None:
    for path, method, operation in _operations(schema, "/health") + _operations(schema, "/ready"):
        assert "security" not in operation, f"{method.upper()} {path} must not need a key"


# --- admin (issue #41, ADR 0022) ---------------------------------------------------------


def test_the_admin_scheme_is_separate(schema: Schema) -> None:
    scheme = schema["components"]["securitySchemes"]["AdminToken"]

    assert (scheme["type"], scheme["scheme"]) == ("http", "bearer")
    assert "LEXIS_ADMIN_TOKEN" in scheme["description"]


def test_every_admin_operation_requires_the_admin_token(schema: Schema) -> None:
    operations = _operations(schema, "/admin/")
    assert {(m, p) for p, m, _ in operations} >= {
        ("post", "/admin/keys"),
        ("get", "/admin/keys"),
        ("post", "/admin/keys/{key_id}/revoke"),
    }

    for path, method, operation in operations:
        where = f"{method.upper()} {path}"
        assert operation.get("security") == [{"AdminToken": []}], f"{where}: not admin-only"
        assert operation["tags"] == ["admin"], f"{where}: tag it admin"
        assert "401" in operation["responses"], f"{where}: 401 not documented"


def test_the_admin_router_itself_requires_the_token() -> None:
    dependencies = [
        d.dependency for d in admin_keys.router.dependencies if isinstance(d, params.Depends)
    ]
    assert require_admin in dependencies


# --- rate limiting (issue #42, ADR 0023) -------------------------------------------------


def test_the_v1_router_itself_enforces_the_rate_limit() -> None:
    dependencies = [d.dependency for d in v1.router.dependencies if isinstance(d, params.Depends)]
    assert enforce_rate_limit in dependencies


def test_every_v1_operation_documents_429_and_its_headers(schema: Schema) -> None:
    for path, method, operation in _operations(schema, "/v1/"):
        where = f"{method.upper()} {path}"
        assert "429" in operation["responses"], f"{where}: 429 not documented"
        headers = operation["responses"]["429"]["headers"]
        assert {"Retry-After", "RateLimit", "RateLimit-Policy"} <= set(headers), where
