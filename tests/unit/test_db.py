"""Database layer without a database: URLs, engine settings, lifecycle, session dependency
(issue #37, ADR 0018). Behaviour against real Postgres is in tests/integration/test_database.py.
"""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy.pool import AsyncAdaptedQueuePool
from starlette.types import Message, Receive, Scope, Send

from lexis.core.settings import Settings
from lexis.db.engine import async_database_url, create_engine
from lexis.db.session import SessionDep
from lexis.main import create_app


def _settings(**overrides: Any) -> Settings:  # pydantic validates the values
    values: dict[str, Any] = {
        "postgres_password": SecretStr("x"),
        "redis_password": SecretStr("x"),
        "api_key_pepper": SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        "admin_token": SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
    }
    return Settings(**{**values, **overrides})


# --- URLs ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://u:p@db:5432/lexis",
        "postgres://u:p@db:5432/lexis",  # Fly.io / Heroku style
        "postgresql+asyncpg://u:p@db:5432/lexis",
    ],
)
def test_urls_are_normalised_to_the_asyncpg_driver(dsn: str) -> None:
    url = async_database_url(SecretStr(dsn))

    assert url.drivername == "postgresql+asyncpg"
    assert (url.username, url.host, url.port, url.database) == ("u", "db", 5432, "lexis")


def test_special_characters_in_passwords_survive_normalisation() -> None:
    settings = _settings(postgres_password=SecretStr("p@ss:w/rd#1"))

    password = async_database_url(settings.database_dsn()).password
    assert password == "p@ss:w/rd#1"  # noqa: S105 - a fake password is what this test checks


def test_the_url_never_renders_the_password() -> None:
    url = async_database_url(SecretStr("postgresql://u:hunter2@db/lexis"))

    assert "hunter2" not in str(url)
    assert "hunter2" not in repr(url)


@pytest.mark.parametrize("dsn", ["mysql://u:p@db/x", "sqlite:///x.db"])
def test_other_databases_are_rejected(dsn: str) -> None:
    with pytest.raises(ValueError, match="PostgreSQL"):
        async_database_url(SecretStr(dsn))


# --- engine ----------------------------------------------------------------------------


def test_engine_uses_the_pool_settings() -> None:
    engine = create_engine(_settings(db_pool_size=7, db_pool_timeout_s=2.5))

    pool = engine.pool
    assert isinstance(pool, AsyncAdaptedQueuePool)  # a bounded pool, not one connection per call
    assert (pool.size(), pool.timeout()) == (7, 2.5)


def test_creating_an_app_opens_no_connection() -> None:
    # Port 1 refuses connections: building the app must not try.
    app = create_app(_settings(postgres_port=1), readiness_checks=[])

    assert app.state.engine.pool.checkedout() == 0


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = 0

    async def dispose(self) -> None:
        self.disposed += 1


async def test_the_engine_is_disposed_on_shutdown() -> None:
    app = create_app(_settings(), readiness_checks=[])
    # AsyncEngine's methods can't be patched on the instance; swap in a fake engine instead.
    await app.state.engine.dispose()
    app.state.engine = FakeEngine()

    async with LifespanManager(app):
        assert app.state.engine.disposed == 0

    assert app.state.engine.disposed == 1


# --- session dependency ----------------------------------------------------------------


class FakeSession:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def rollback(self) -> None:
        self.events.append("rollback")

    async def close(self) -> None:
        self.events.append("close")

    async def commit(self) -> None:  # pragma: no cover - the dependency must never call it
        self.events.append("commit")


class _RecordResponseStart:
    """ASGI wrapper that records when the response starts, to order it against cleanup."""

    def __init__(self, app: FastAPI, events: list[str]) -> None:
        self.app = app
        self.events = events

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def recording_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                self.events.append(f"response {message['status']}")
            await send(message)

        await self.app(scope, receive, recording_send)


@pytest.fixture
async def events_and_client() -> AsyncIterator[tuple[list[str], AsyncClient]]:
    events: list[str] = []
    app = create_app(_settings(), readiness_checks=[])
    app.state.sessionmaker = lambda: FakeSession(events)

    @app.get("/_ok")
    async def ok(session: SessionDep) -> dict[str, bool]:
        events.append("endpoint")
        return {"ok": True}

    @app.get("/_fails")
    async def fails(session: SessionDep) -> None:
        events.append("endpoint")
        raise RuntimeError("write failed halfway")

    transport = ASGITransport(app=_RecordResponseStart(app, events), raise_app_exceptions=False)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield events, c


async def test_session_is_closed_before_the_response_and_never_auto_committed(
    events_and_client: tuple[list[str], AsyncClient],
) -> None:
    events, client = events_and_client

    assert (await client.get("/_ok")).status_code == 200
    assert events == ["endpoint", "close", "response 200"]


async def test_a_failing_request_is_rolled_back_before_the_response(
    events_and_client: tuple[list[str], AsyncClient],
) -> None:
    events, client = events_and_client

    assert (await client.get("/_fails")).status_code == 500
    assert events == ["endpoint", "rollback", "close", "response 500"]
