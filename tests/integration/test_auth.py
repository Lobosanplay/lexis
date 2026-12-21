"""API key authentication on /v1 and GET /v1/me, against real Postgres (issue #40, ADR 0021)."""

import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lexis.auth.dependencies import PrincipalDep, get_principal
from lexis.auth.keys import NewKey, generate_key, hash_secret
from lexis.auth.models import ApiKey
from lexis.auth.repository import ApiKeyRepository
from lexis.core.logging import configure_logging
from lexis.core.settings import Settings
from lexis.db.session import get_session
from lexis.main import create_app

# --- fixtures ---------------------------------------------------------------------------


class _Echo(BaseModel):
    value: int


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    yield stream
    logging.getLogger().handlers.clear()  # don't leak the test stream into other tests


def _log_lines(stream: io.StringIO) -> list[dict[str, Any]]:  # JSON log lines are untyped
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


@pytest.fixture
def app(settings: Settings, db_session: AsyncSession, log_stream: io.StringIO) -> FastAPI:
    # DEBUG: "the key is never logged" must hold at every level, not just the default one.
    json_settings = settings.model_copy(update={"log_format": "json", "log_level": "DEBUG"})
    app = create_app(json_settings, readiness_checks=[])
    configure_logging(json_settings, stream=log_stream)  # the real pipeline, captured

    async def test_session() -> AsyncIterator[AsyncSession]:
        yield db_session  # every request joins the test transaction (rolled back after)

    app.dependency_overrides[get_session] = test_session

    # A test-only router protected like /v1, with a body, to check that auth comes first.
    protected = APIRouter(dependencies=[Depends(get_principal)])  # full paths, no prefix

    @protected.post("/_protected/echo")
    async def echo(body: _Echo, principal: PrincipalDep) -> dict[str, Any]:
        return {"value": body.value, "key": principal.public_id}

    app.include_router(protected)
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


async def _issue(session: AsyncSession, settings: Settings, name: str = "playground") -> NewKey:
    key = generate_key()
    await ApiKeyRepository(session).add(
        public_id=key.public_id,
        name=name,
        secret_hash=hash_secret(settings.api_key_pepper_secret(), key.public_id, key.secret),
    )
    await session.commit()
    return key


def _bearer(key: NewKey) -> dict[str, str]:
    return {"Authorization": f"Bearer {key.plaintext.get_secret_value()}"}


def _comparable(response: Response) -> tuple[int, dict[str, Any], str | None, str | None]:
    """Everything a client sees, minus the per-request id."""
    body = response.json()
    body.pop("request_id")
    return (
        response.status_code,
        body,
        response.headers.get("www-authenticate"),
        response.headers.get("content-type"),
    )


# --- accepted ---------------------------------------------------------------------------


async def test_me_describes_the_calling_key(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings, name="playground")

    response = await client.get("/v1/me", headers=_bearer(key))

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == key.public_id  # the public id, never the internal row id
    assert body["name"] == "playground"
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None
    assert body["last_used_at"] is not None  # this request counted as a use
    assert set(body) == {"id", "name", "created_at", "last_used_at"}


async def test_the_scheme_is_case_insensitive(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings)
    plaintext = key.plaintext.get_secret_value()

    response = await client.get("/v1/me", headers={"Authorization": f"bearer {plaintext}"})

    assert response.status_code == 200  # RFC 9110: auth schemes are case-insensitive


async def test_the_key_is_looked_up_once_per_request(
    client: AsyncClient,
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The router dependency and the endpoint's PrincipalDep share one cached result.
    key = await _issue(db_session, settings)
    lookups: list[str] = []
    real = ApiKeyRepository.by_public_id

    async def counting(self: ApiKeyRepository, public_id: str) -> ApiKey | None:
        lookups.append(public_id)
        return await real(self, public_id)

    monkeypatch.setattr(ApiKeyRepository, "by_public_id", counting)

    assert (await client.get("/v1/me", headers=_bearer(key))).status_code == 200
    assert lookups == [key.public_id]


# --- rejected, all alike ---------------------------------------------------------------


async def _revoked(session: AsyncSession, settings: Settings) -> NewKey:
    key = await _issue(session, settings)
    await session.execute(
        update(ApiKey).where(ApiKey.public_id == key.public_id).values(revoked_at=datetime.now(UTC))
    )
    await session.commit()
    return key


async def _rejections(session: AsyncSession, settings: Settings) -> dict[str, dict[str, str]]:
    good = await _issue(session, settings)
    revoked = await _revoked(session, settings)
    plaintext = good.plaintext.get_secret_value()
    flipped = plaintext[:-1] + ("B" if plaintext[-1] == "A" else "A")
    # A well-formed key whose public id exists, stored with the hash of another secret.
    impostor = generate_key()
    await ApiKeyRepository(session).add(
        public_id=impostor.public_id,
        name="impostor",
        secret_hash=hash_secret(
            settings.api_key_pepper_secret(), impostor.public_id, generate_key().secret
        ),
    )
    await session.commit()
    return {
        "missing header": {},
        "other scheme": {"Authorization": f"Basic {plaintext}"},
        "empty bearer": {"Authorization": "Bearer "},
        "malformed": {"Authorization": "Bearer lx_not-a-key"},
        "bad checksum": {"Authorization": f"Bearer {flipped}"},
        "unknown key": _bearer(generate_key()),
        "wrong secret": _bearer(impostor),
        "revoked": _bearer(revoked),
    }


async def test_every_rejection_gets_the_same_401(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    cases = await _rejections(db_session, settings)

    responses = {name: await client.get("/v1/me", headers=h) for name, h in cases.items()}

    first = _comparable(responses["missing header"])
    assert first[0] == 401
    assert first[1]["code"] == "UNAUTHORIZED"
    assert first[2] == "Bearer"
    assert first[3] == "application/problem+json"
    for name, response in responses.items():
        assert _comparable(response) == first, f"{name} differs: clients could tell them apart"


async def test_rejections_are_logged_with_a_reason_but_never_the_key(
    client: AsyncClient,
    db_session: AsyncSession,
    settings: Settings,
    log_stream: io.StringIO,
) -> None:
    cases = await _rejections(db_session, settings)
    for headers in cases.values():
        await client.get("/v1/me", headers=headers)

    lines = _log_lines(log_stream)
    reasons = [e["reason"] for e in lines if e["event"] == "authentication_failed"]
    assert sorted(set(reasons)) == ["malformed", "missing", "revoked", "unknown", "wrong_secret"]
    for headers in cases.values():
        if value := headers.get("Authorization", "").partition(" ")[2]:
            assert value not in log_stream.getvalue()


async def test_authentication_comes_before_body_validation(client: AsyncClient) -> None:
    # Strangers learn nothing about request schemas: 401, not 422.
    response = await client.post("/_protected/echo", json={"value": "not-a-number"})

    assert response.status_code == 401


async def test_broken_json_is_rejected_before_authentication(client: AsyncClient) -> None:
    # Known limitation (ADR 0021): FastAPI decodes JSON before running dependencies. The 422
    # says only "JSON decode error", nothing about the schema.
    response = await client.post(
        "/_protected/echo", content=b"{not json", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert [e["type"] for e in response.json()["errors"]] == ["json_invalid"]


async def test_an_authenticated_request_reaches_body_validation(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings)

    bad = await client.post("/_protected/echo", json={"value": "x"}, headers=_bearer(key))
    good = await client.post("/_protected/echo", json={"value": 7}, headers=_bearer(key))

    assert bad.status_code == 422
    assert good.json() == {"value": 7, "key": key.public_id}


# --- last_used_at, throttled ------------------------------------------------------------


async def _last_used(session: AsyncSession, key: NewKey) -> datetime | None:
    return await session.scalar(
        select(ApiKey.last_used_at)
        .where(ApiKey.public_id == key.public_id)
        .execution_options(populate_existing=True)
    )


async def _set_last_used(session: AsyncSession, key: NewKey, value: datetime) -> None:
    await session.execute(
        update(ApiKey).where(ApiKey.public_id == key.public_id).values(last_used_at=value)
    )
    await session.commit()


async def test_last_used_is_recorded_on_first_use(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings)
    assert await _last_used(db_session, key) is None

    await client.get("/v1/me", headers=_bearer(key))

    assert await _last_used(db_session, key) is not None


async def test_a_recent_use_is_not_rewritten(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings)
    recent = datetime.now(UTC) - timedelta(seconds=settings.api_key_last_used_interval_s - 60)
    await _set_last_used(db_session, key, recent)

    await client.get("/v1/me", headers=_bearer(key))

    assert await _last_used(db_session, key) == recent  # inside the interval: no write


async def test_a_stale_use_is_refreshed(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    key = await _issue(db_session, settings)
    stale = datetime.now(UTC) - timedelta(seconds=settings.api_key_last_used_interval_s + 60)
    await _set_last_used(db_session, key, stale)

    response = await client.get("/v1/me", headers=_bearer(key))

    refreshed = await _last_used(db_session, key)
    assert refreshed is not None
    assert refreshed > stale
    assert datetime.fromisoformat(response.json()["last_used_at"]) == refreshed


async def test_a_recent_use_issues_no_update_at_all(
    client: AsyncClient,
    db_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The point of the throttle: most requests don't send an UPDATE, not just "change nothing".
    key = await _issue(db_session, settings)
    await _set_last_used(db_session, key, datetime.now(UTC))
    touches: list[int] = []
    real = ApiKeyRepository.touch_last_used

    async def counting(self: ApiKeyRepository, key_id: int, *, cutoff: datetime) -> datetime | None:
        touches.append(key_id)
        return await real(self, key_id, cutoff=cutoff)

    monkeypatch.setattr(ApiKeyRepository, "touch_last_used", counting)

    for _ in range(3):
        assert (await client.get("/v1/me", headers=_bearer(key))).status_code == 200
    assert touches == []


async def test_the_update_itself_is_conditional(
    db_session: AsyncSession, settings: Settings
) -> None:
    # Two requests can both see a stale value; only the first UPDATE may change the row.
    key = await _issue(db_session, settings)
    stored = await ApiKeyRepository(db_session).by_public_id(key.public_id)
    assert stored is not None
    cutoff = datetime.now(UTC) - timedelta(minutes=5)
    repository = ApiKeyRepository(db_session)

    first = await repository.touch_last_used(stored.id, cutoff=cutoff)
    second = await repository.touch_last_used(stored.id, cutoff=cutoff)

    assert first is not None
    assert second is None  # the WHERE no longer matched: no write


# --- logging context ---------------------------------------------------------------------


async def test_the_key_id_is_on_the_access_log_line(
    client: AsyncClient, db_session: AsyncSession, settings: Settings, log_stream: io.StringIO
) -> None:
    # The access log writes after the endpoint returns; the id bound during auth must survive.
    key = await _issue(db_session, settings)

    await client.get("/v1/me", headers=_bearer(key))

    [access] = [e for e in _log_lines(log_stream) if e.get("route") == "/v1/me"]
    assert access["logger"] == "lexis.access"
    assert access["api_key_id"] == key.public_id
    assert key.secret.get_secret_value() not in log_stream.getvalue()
