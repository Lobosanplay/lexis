"""Integration tests use the real services and the repo's `.env` (ADR 0012).

The root `isolated_env` fixture empties the cwd and LEXIS_* vars for every test. Here the
`settings` fixture is overridden to read the repo-root `.env` that compose also uses.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from db_test_model import TestBase
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from lexis.core.settings import Settings
from lexis.db.engine import async_database_url

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    if not (REPO_ROOT / ".env").exists():
        pytest.fail(
            "integration tests need .env: cp .env.example .env && podman compose up -d --wait"
        )
    monkeypatch.chdir(REPO_ROOT)
    return Settings()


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


async def _recreate_test_database(admin_url: URL, test_url: URL) -> None:
    # CREATE/DROP DATABASE can't run inside a transaction: use AUTOCOMMIT.
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    async with admin.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DATABASE}" WITH (FORCE)'))
        await connection.execute(text(f'CREATE DATABASE "{TEST_DATABASE}"'))
    await admin.dispose()

    engine = create_async_engine(test_url, poolclass=NullPool)
    async with engine.begin() as connection:
        # Until Alembic exists (#38), the schema comes from metadata.
        await connection.run_sync(TestBase.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session")
def test_database_url() -> URL:
    """URL of a freshly created `lexis_test` database (built once, on its own event loop)."""
    if not (REPO_ROOT / ".env").exists():
        pytest.fail("integration tests need .env: cp .env.example .env")
    admin_url = async_database_url(_repo_settings().database_dsn())
    test_url = admin_url.set(database=TEST_DATABASE)
    asyncio.run(_recreate_test_database(admin_url, test_url))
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
        session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()
