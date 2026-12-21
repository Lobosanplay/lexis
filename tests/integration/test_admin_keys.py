"""Admin endpoints for API keys, against real Postgres (issue #41, ADR 0022)."""

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import log_lines
from lexis.auth.models import ApiKey
from lexis.core.settings import Settings


@pytest.fixture
async def client(db_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=db_app)
    async with LifespanManager(db_app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


@pytest.fixture
def admin(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.admin_token_secret().get_secret_value()}"}


async def _create(client: AsyncClient, admin: dict[str, str], name: str = "playground") -> Response:
    return await client.post("/admin/keys", json={"name": name}, headers=admin)


def _bearer(plaintext: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {plaintext}"}


# --- create ----------------------------------------------------------------------------


async def test_create_returns_the_key_once_and_it_works(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    created = await _create(client, admin, name="  playground  ")

    assert created.status_code == 201
    body = created.json()
    assert set(body) == {
        "id",
        "name",
        "created_at",
        "last_used_at",
        "revoked_at",
        "rate_limit",
        "monthly_quota",
        "key",
    }
    assert body["rate_limit"] is None  # the default from settings applies
    assert body["monthly_quota"] is None
    assert body["name"] == "playground"  # trimmed
    assert body["key"].startswith(f"lx_{body['id']}_")
    assert (body["last_used_at"], body["revoked_at"]) == (None, None)
    # Secrets must not be kept by browsers or proxies.
    assert created.headers["cache-control"] == "no-store"

    me = await client.get("/v1/me", headers=_bearer(body["key"]))
    assert me.status_code == 200
    assert me.json()["id"] == body["id"]


async def test_only_the_hash_is_stored(
    client: AsyncClient, admin: dict[str, str], db_session: AsyncSession
) -> None:
    body = (await _create(client, admin)).json()

    stored = await db_session.scalar(select(ApiKey).where(ApiKey.public_id == body["id"]))
    assert stored is not None
    assert len(stored.secret_hash) == 32
    assert body["key"].split("_")[2][:43].encode() not in stored.secret_hash


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {"name": "ok", "extra": 1},
        {"name": "ok", "rate_limit": 0},
        {"name": "ok", "rate_limit": 100_001},
        {"name": "ok", "rate_limit": 1.5},
        {"name": "ok", "monthly_quota": 0},
        {"name": "ok", "monthly_quota": 100_000_001},
    ],
)
async def test_invalid_names_are_rejected(
    client: AsyncClient, admin: dict[str, str], payload: dict[str, Any]
) -> None:
    response = await client.post("/admin/keys", json=payload, headers=admin)

    assert response.status_code == 422


# --- list ------------------------------------------------------------------------------


async def test_the_list_never_contains_secrets_or_hashes(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    plaintext = (await _create(client, admin)).json()["key"]

    listed = await client.get("/admin/keys", headers=admin)

    assert listed.status_code == 200
    [item] = listed.json()["items"]
    assert set(item) == {
        "id",
        "name",
        "created_at",
        "last_used_at",
        "revoked_at",
        "rate_limit",
        "monthly_quota",
    }
    assert plaintext.split("_")[2] not in listed.text


async def test_pages_cover_every_key_once_newest_first(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    created = [(await _create(client, admin, name=f"k{i}")).json()["id"] for i in range(5)]

    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        params = {"limit": "2"} | ({"cursor": cursor} if cursor else {})
        page = (await client.get("/admin/keys", params=params, headers=admin)).json()
        pages += 1
        assert len(page["items"]) <= 2
        seen += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == list(reversed(created))
    assert pages == 3  # 2 + 2 + 1


@pytest.mark.parametrize("params", [{"limit": "0"}, {"limit": "201"}, {"cursor": "not-an-id"}])
async def test_list_parameters_are_bounded(
    client: AsyncClient, admin: dict[str, str], params: dict[str, str]
) -> None:
    response = await client.get("/admin/keys", params=params, headers=admin)

    assert response.status_code == 422


async def test_a_cursor_for_an_unknown_key_is_rejected(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    response = await client.get("/admin/keys", params={"cursor": "A" * 16}, headers=admin)

    assert response.status_code == 422


# --- revoke ----------------------------------------------------------------------------


async def test_a_revoked_key_stops_working_immediately(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    body = (await _create(client, admin)).json()
    assert (await client.get("/v1/me", headers=_bearer(body["key"]))).status_code == 200

    revoked = await client.post(f"/admin/keys/{body['id']}/revoke", headers=admin)

    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    assert "key" not in revoked.json()
    assert (await client.get("/v1/me", headers=_bearer(body["key"]))).status_code == 401


async def test_revoking_twice_keeps_the_first_time(
    client: AsyncClient, admin: dict[str, str], db_session: AsyncSession
) -> None:
    key_id = (await _create(client, admin)).json()["id"]
    # Postgres's now() is the *transaction's* start time, and a whole test is one transaction:
    # a second revoke here would get the same now(). So the first revocation is set in the past.
    first = datetime(2026, 1, 1, tzinfo=UTC)
    await db_session.execute(
        update(ApiKey).where(ApiKey.public_id == key_id).values(revoked_at=first)
    )
    await db_session.commit()

    again = await client.post(f"/admin/keys/{key_id}/revoke", headers=admin)

    assert again.status_code == 200  # idempotent: a retry is safe
    assert datetime.fromisoformat(again.json()["revoked_at"]) == first


async def test_revoking_an_unknown_key_is_404(client: AsyncClient, admin: dict[str, str]) -> None:
    response = await client.post(f"/admin/keys/{'A' * 16}/revoke", headers=admin)

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


async def test_the_revocation_is_committed(
    client: AsyncClient, admin: dict[str, str], db_session: AsyncSession
) -> None:
    key_id = (await _create(client, admin)).json()["id"]
    await client.post(f"/admin/keys/{key_id}/revoke", headers=admin)

    # A rollback discards anything flushed but not committed (the commit only released a
    # savepoint inside the test transaction, which survives this rollback).
    await db_session.rollback()
    revoked_at: datetime | None = await db_session.scalar(
        select(ApiKey.revoked_at).where(ApiKey.public_id == key_id)
    )
    assert revoked_at is not None


# --- admin authentication --------------------------------------------------------------


async def test_admin_routes_reject_everything_but_the_admin_token(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    client_key = (await _create(client, admin)).json()["key"]
    token = admin["Authorization"].removeprefix("Bearer ")
    attempts = {
        "missing": {},
        "wrong token": _bearer("w" * len(token)),
        "token prefix": _bearer(token[:-1]),
        "a client API key": _bearer(client_key),
        "other scheme": {"Authorization": f"Basic {token}"},
    }

    for name, headers in attempts.items():
        for method, path in [
            ("POST", "/admin/keys"),
            ("GET", "/admin/keys"),
            ("POST", f"/admin/keys/{'A' * 16}/revoke"),
        ]:
            response = await client.request(method, path, headers=headers, json={"name": "x"})
            assert response.status_code == 401, f"{name} on {method} {path}"
            assert response.headers["www-authenticate"] == "Bearer"
            assert response.json()["code"] == "UNAUTHORIZED"


async def test_the_admin_token_is_not_an_api_key(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    assert (await client.get("/v1/me", headers=admin)).status_code == 401


# --- audit logging -----------------------------------------------------------------------


async def test_every_admin_action_is_logged_without_secrets(
    client: AsyncClient, admin: dict[str, str], log_stream: io.StringIO
) -> None:
    body = (await _create(client, admin, name="audited")).json()
    await client.get("/admin/keys", headers=admin)
    await client.post(f"/admin/keys/{body['id']}/revoke", headers=admin)
    await client.get("/admin/keys", headers={"Authorization": "Bearer nope"})

    events = {e["event"]: e for e in log_lines(log_stream) if e["logger"] == "lexis.admin"}
    assert events["api_key_created"]["api_key_id"] == body["id"]
    assert events["api_key_created"]["name"] == "audited"
    assert events["api_key_revoked"]["api_key_id"] == body["id"]
    assert events["api_keys_listed"]["count"] == 1
    assert events["admin_authentication_failed"]["reason"] == "wrong_token"

    output = log_stream.getvalue()
    assert body["key"] not in output
    assert body["key"].split("_")[2] not in output
    assert admin["Authorization"].removeprefix("Bearer ") not in output


# --- per-key rate limit (issue #42, ADR 0023) ---------------------------------------------


async def test_a_key_can_be_created_with_its_own_rate_limit(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    created = (
        await client.post(
            "/admin/keys", json={"name": "batch-job", "rate_limit": 600}, headers=admin
        )
    ).json()

    assert created["rate_limit"] == 600
    [listed] = (await client.get("/admin/keys", headers=admin)).json()["items"]
    assert listed["rate_limit"] == 600


async def test_a_key_can_be_created_with_its_own_monthly_quota(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    created = (
        await client.post(
            "/admin/keys", json={"name": "big-batch", "monthly_quota": 250_000}, headers=admin
        )
    ).json()

    assert created["monthly_quota"] == 250_000
    [listed] = (await client.get("/admin/keys", headers=admin)).json()["items"]
    assert listed["monthly_quota"] == 250_000
