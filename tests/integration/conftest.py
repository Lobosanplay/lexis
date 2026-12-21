"""Integration tests use the real services and the repo's `.env` (ADR 0012).

The root `isolated_env` fixture empties the cwd and LEXIS_* vars for every test. Here the
`settings` fixture is overridden to read the repo-root `.env` that compose also uses, pointed at
the migrated `lexis_test` database so tests never touch development data (ADR 0019).
"""

import asyncio
import io
import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import redis.asyncio as aioredis
from alembic import command
from db_test_model import TestBase
from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from lexis.core.logging import configure_logging
from lexis.core.settings import Settings
from lexis.db import migrate
from lexis.db.engine import async_database_url
from lexis.db.session import get_session
from lexis.main import create_app
from lexis.quota.store import QuotaStore
from lexis.ratelimit.limiter import RateLimiter

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, test_database_url: URL) -> Settings:
    monkeypatch.chdir(REPO_ROOT)
    return Settings(postgres_db=test_database_url.database or "")


# --- test database (issue #37, ADR 0018) ------------------------------------------------
#
# `lexis_test` is recreated once per test run on the compose Postgres. Each test then runs
# inside a transaction that is rolled back, so tests never see each other's rows, in any order.

TEST_DATABASE = "lexis_test"


def _repo_settings() -> Settings:
    # Same as the `settings` fixture (which is per test): read `.env` from the repo root.
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(REPO_ROOT)
        return Settings()


async def recreate_database(admin_url: URL, name: str) -> None:
    """Drop and create an empty database. Also used by the migration tests' scratch database."""
    # CREATE/DROP DATABASE can't run inside a transaction: use AUTOCOMMIT.
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with admin.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await admin.dispose()


async def _create_test_only_tables(test_url: URL) -> None:
    engine = create_async_engine(test_url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(TestBase.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> URL:
    """URL of a freshly created `lexis_test` database (built once, on its own event loop)."""
    if not (REPO_ROOT / ".env").exists():
        pytest.fail("integration tests need .env: cp .env.example .env")
    admin_url = async_database_url(_repo_settings().database_dsn())
    test_url = admin_url.set(database=TEST_DATABASE)
    asyncio.run(recreate_database(admin_url, TEST_DATABASE))
    # The real schema, built by the migrations exactly as in production. Called outside any
    # event loop: Alembic's env.py starts its own (asyncio.run).
    command.upgrade(migrate.alembic_config(test_url), "head")
    asyncio.run(_create_test_only_tables(test_url))  # plus the test-only `Note` table
    return test_url


@pytest.fixture
async def db_session(test_database_url: URL) -> AsyncIterator[AsyncSession]:
    """A session inside a transaction that is always rolled back.

    `join_transaction_mode="create_savepoint"`: code under test may call `commit()`; that only
    releases a SAVEPOINT, and the outer transaction is still rolled back at the end.
    """
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        # expire_on_commit matches the app's sessionmaker (lexis.db.session): without it, code
        # that commits and then reads an attribute works in production but fails here.
        session = AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


# --- an app on the test database, with its JSON logs captured (issues #40, #41) ------------


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    yield stream
    logging.getLogger().handlers.clear()  # don't leak the test stream into other tests


def log_lines(stream: io.StringIO) -> list[dict[str, Any]]:  # JSON log lines are untyped
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


@pytest.fixture
def db_app(settings: Settings, db_session: AsyncSession, log_stream: io.StringIO) -> FastAPI:
    """The real app, its requests joined to `db_session`'s transaction, logging JSON at DEBUG.

    DEBUG: "a secret is never logged" must hold at every level, not just the default one.
    """
    json_settings = settings.model_copy(update={"log_format": "json", "log_level": "DEBUG"})
    app = create_app(json_settings, readiness_checks=[])
    configure_logging(json_settings, stream=log_stream)  # the real pipeline, captured

    async def test_session() -> AsyncIterator[AsyncSession]:
        yield db_session  # every request joins the test transaction (rolled back after)

    app.dependency_overrides[get_session] = test_session
    return app


# --- Redis for the rate limiter (issue #42, ADR 0023) ------------------------------------


class FakeClock:
    """A controllable clock in Unix milliseconds: tests move time instead of sleeping."""

    def __init__(self, start_ms: int = 1_800_000_000_000) -> None:  # a multiple of any window
        self.now_ms = start_ms

    def __call__(self) -> int:
        return self.now_ms

    def advance(self, seconds: float) -> None:
        self.now_ms += round(seconds * 1000)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def redis_client(settings: Settings) -> AsyncIterator[Redis]:
    client = aioredis.from_url(settings.redis_dsn().get_secret_value())
    yield client
    await client.aclose()


@pytest.fixture
def rate_limit_prefix() -> str:
    """A key prefix of its own per test, so tests never share counters or touch dev data.

    Also used by the quota counters (#43): their keys end in a month, never a window number.

    No cleanup: every counter expires after two windows of real time (tested), whatever the
    fake clock says.
    """
    return f"lexis-test:rl:{uuid.uuid4().hex}"


@pytest.fixture
def rate_limiter(redis_client: Redis, clock: FakeClock, rate_limit_prefix: str) -> RateLimiter:
    return RateLimiter(redis_client, clock=clock, prefix=rate_limit_prefix)


@pytest.fixture
def quota_store(redis_client: Redis, clock: FakeClock, rate_limit_prefix: str) -> QuotaStore:
    """Quota counters on the fake clock, under the test's own prefix (issue #43)."""
    return QuotaStore(redis_client, clock=clock, prefix=rate_limit_prefix)
