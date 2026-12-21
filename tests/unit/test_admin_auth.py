"""The admin token check (issue #41, ADR 0022). Endpoint behaviour: tests/integration/."""

import hmac
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from lexis.core.settings import Settings


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


async def test_the_token_is_compared_in_constant_time(
    client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `==` on bytes stops at the first difference: its timing leaks how much of a guess matched.
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        compared.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    token = settings.admin_token_secret().get_secret_value()

    # A wrong token of the same length: rejected before any database access.
    response = await client.get(
        "/admin/keys", headers={"Authorization": f"Bearer {'w' * len(token)}"}
    )

    assert response.status_code == 401
    assert compared == [(b"w" * len(token), token.encode())]
