"""Rate limiting on /v1 through the app: headers, 429, per-key limits, Redis down (#42, ADR 0023).

The limiter's arithmetic is tested in test_rate_limiter.py; here, what clients see.
"""

import io
from collections.abc import AsyncIterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from conftest import FakeClock, log_lines
from lexis.core.settings import Settings
from lexis.ratelimit.limiter import RateLimiter, connect_redis

LIMIT = 3
WINDOW_S = 60


@pytest.fixture
def app(db_app: FastAPI, rate_limiter: RateLimiter) -> FastAPI:
    settings: Settings = db_app.state.settings
    db_app.state.settings = settings.model_copy(
        update={"rate_limit_requests": LIMIT, "rate_limit_window_s": WINDOW_S}
    )
    db_app.state.rate_limiter = rate_limiter  # fake clock, a key prefix of its own
    return db_app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


@pytest.fixture
def admin(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.admin_token_secret().get_secret_value()}"}


async def _issue(client: AsyncClient, admin: dict[str, str], **fields: Any) -> dict[str, str]:
    created = await client.post("/admin/keys", json={"name": "limited", **fields}, headers=admin)
    assert created.status_code == 201
    return {"Authorization": f"Bearer {created.json()['key']}"}


async def test_every_response_says_how_much_is_left(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    key = await _issue(client, admin)

    responses = [await client.get("/v1/me", headers=key) for _ in range(LIMIT)]

    assert [r.status_code for r in responses] == [200] * LIMIT
    # draft-ietf-httpapi-ratelimit-headers-12: q = quota, a = available, w = window in seconds.
    assert {r.headers["ratelimit-policy"] for r in responses} == {'"default";q=3;w=60'}
    assert [r.headers["ratelimit"] for r in responses] == [
        '"default";a=2;w=60',
        '"default";a=1;w=60',
        '"default";a=0;w=60',
    ]
    assert "retry-after" not in responses[-1].headers


async def test_over_the_limit_is_429_with_retry_after(
    client: AsyncClient, admin: dict[str, str], clock: FakeClock
) -> None:
    key = await _issue(client, admin)
    for _ in range(LIMIT):
        await client.get("/v1/me", headers=key)

    limited = await client.get("/v1/me", headers=key)

    assert limited.status_code == 429
    assert limited.headers["content-type"] == "application/problem+json"
    body = limited.json()
    assert (body["code"], body["status"], body["title"]) == (
        "RATE_LIMITED",
        429,
        "Too Many Requests",
    )
    assert body["request_id"] == limited.headers["x-request-id"]
    retry_after = int(limited.headers["retry-after"])
    assert retry_after > 0
    assert limited.headers["ratelimit-policy"] == '"default";q=3;w=60'
    # w on a 429 is the wait itself: no earlier than Retry-After (draft §5).
    assert limited.headers["ratelimit"] == f'"default";a=0;w={retry_after}'

    clock.advance(retry_after)
    assert (await client.get("/v1/me", headers=key)).status_code == 200


async def test_a_key_can_have_its_own_limit(client: AsyncClient, admin: dict[str, str]) -> None:
    key = await _issue(client, admin, rate_limit=1)

    first = await client.get("/v1/me", headers=key)
    second = await client.get("/v1/me", headers=key)

    assert first.headers["ratelimit-policy"] == '"default";q=1;w=60'
    assert (first.status_code, second.status_code) == (200, 429)


async def test_keys_do_not_share_a_limit(client: AsyncClient, admin: dict[str, str]) -> None:
    noisy, quiet = await _issue(client, admin), await _issue(client, admin)
    for _ in range(LIMIT + 1):
        await client.get("/v1/me", headers=noisy)

    assert (await client.get("/v1/me", headers=quiet)).status_code == 200


async def test_unauthenticated_requests_get_401_and_no_rate_limit_headers(
    client: AsyncClient,
) -> None:
    # Authentication runs first: without a key there's nothing to count against.
    for _ in range(LIMIT + 1):
        response = await client.get("/v1/me", headers={"Authorization": "Bearer nope"})
        assert response.status_code == 401
        assert "ratelimit" not in response.headers


async def test_admin_routes_are_not_rate_limited(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    for _ in range(LIMIT + 1):
        response = await client.get("/admin/keys", headers=admin)
        assert response.status_code == 200
        assert "ratelimit" not in response.headers


async def test_rejections_are_logged_with_the_key_id(
    client: AsyncClient, admin: dict[str, str], log_stream: io.StringIO
) -> None:
    key = await _issue(client, admin)
    for _ in range(LIMIT + 1):
        await client.get("/v1/me", headers=key)

    public_id = key["Authorization"].split("_")[1]
    [event] = [e for e in log_lines(log_stream) if e["event"] == "rate_limited"]
    assert event["api_key_id"] == public_id
    assert event["retry_after_s"] > 0
    assert event["level"] == "info"


async def test_with_redis_down_requests_are_served_without_headers(
    app: FastAPI,
    client: AsyncClient,
    admin: dict[str, str],
    clock: FakeClock,
    log_stream: io.StringIO,
) -> None:
    key = await _issue(client, admin)
    # Built like the app's client (no retries); port 1: nothing listens, refused at once.
    unreachable = connect_redis(SecretStr("redis://127.0.0.1:1/0"), timeout_s=0.25)
    app.state.rate_limiter = RateLimiter(unreachable, clock=clock, prefix="unused")

    responses = [await client.get("/v1/me", headers=key) for _ in range(LIMIT + 1)]

    assert [r.status_code for r in responses] == [200] * (LIMIT + 1)  # fail open
    assert all("ratelimit" not in r.headers for r in responses)
    events = [e["event"] for e in log_lines(log_stream)]
    assert events.count("rate_limit_unavailable") == LIMIT + 1
    await unreachable.aclose()
