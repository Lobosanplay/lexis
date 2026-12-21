"""Access logs record each operation's full route template (issue #40, ADR 0021).

FastAPI 0.168 keeps included routers lazily: for a route under a router with a `prefix`,
`scope["route"].path` is the *relative* path (`/me`, not `/v1/me`), and the full template is only
reachable through private internals. Lexis therefore declares full paths and no prefixes. This
test covers every operation in the schema, so a new prefixed router fails here.
"""

import io
import json
import logging
import re
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from lexis.core.logging import configure_logging
from lexis.core.settings import Settings
from lexis.main import create_app


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    yield stream
    logging.getLogger().handlers.clear()


@pytest.fixture
async def client_and_schema(
    log_stream: io.StringIO,
) -> AsyncIterator[tuple[AsyncClient, dict[str, Any]]]:
    settings = Settings(
        postgres_password=SecretStr("x"),
        redis_password=SecretStr("x"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
        log_format="json",
        # Probes log at DEBUG when they succeed.
        log_level="DEBUG",
    )
    app = create_app(settings, readiness_checks=[])
    configure_logging(settings, stream=log_stream)
    transport = ASGITransport(app=app)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c, app.openapi()


async def test_every_operation_is_logged_under_its_full_template(
    client_and_schema: tuple[AsyncClient, dict[str, Any]], log_stream: io.StringIO
) -> None:
    client, schema = client_and_schema
    operations = [
        (method.upper(), template)
        for template, methods in schema["paths"].items()
        for method in methods
    ]
    assert ("GET", "/v1/me") in operations

    for method, template in operations:
        # Fill path parameters; no API key, so /v1 answers 401 (logged after the route matched).
        path = re.sub(r"\{[^}]+\}", "x", template)
        await client.request(method, path)

    lines: list[dict[str, Any]] = [
        json.loads(line) for line in log_stream.getvalue().splitlines() if line.strip()
    ]
    logged = [(e["method"], e["route"]) for e in lines if e["logger"] == "lexis.access"]
    assert logged == operations
