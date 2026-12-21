"""Integration tests use the real services and the repo's `.env` (ADR 0012).

The root `isolated_env` fixture empties the cwd and LEXIS_* vars for every test. Here the
`settings` fixture is overridden to read the repo-root `.env` that compose also uses, pointed at
the migrated `lexis_test` database so tests never touch development data (ADR 0019).
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from db_test_model import TestBase
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from lexis.core.settings import Settings
from lexis.db import migrate
from lexis.db.engine import async_database_url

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
