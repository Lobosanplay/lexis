"""Migrations against real Postgres (issue #38, ADR 0019). Needs `podman compose up -d --wait`.

A scratch database `lexis_migrations` is recreated for these tests, so they can move the schema
up and down without touching `lexis_test` (which the other tests use at head).
"""

import asyncio
from collections.abc import AsyncIterator

import pytest
from alembic import command
from sqlalchemy import URL, delete, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from conftest import recreate_database
from lexis.auth.models import ApiKey, UsageEvent
from lexis.core.checks import SchemaCheck, SchemaNotAtHeadError
from lexis.db import migrate

SCRATCH_DATABASE = "lexis_migrations"


@pytest.fixture
def scratch_url(test_database_url: URL) -> URL:
    """An empty database (no tables, no alembic_version)."""
    asyncio.run(recreate_database(test_database_url.set(database="postgres"), SCRATCH_DATABASE))
    return test_database_url.set(database=SCRATCH_DATABASE)


@pytest.fixture
async def scratch_engine(scratch_url: URL) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(scratch_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        names: list[str] = await connection.run_sync(lambda c: inspect(c).get_table_names())
    return set(names)


async def _run(revision: str, url: URL, direction: str = "upgrade") -> None:
    # Alembic's env.py runs its own event loop (asyncio.run), so call it from a worker thread.
    config = migrate.alembic_config(url)
    step = command.upgrade if direction == "upgrade" else command.downgrade
    await asyncio.to_thread(step, config, revision)


async def test_upgrade_downgrade_upgrade_round_trips(
    scratch_url: URL, scratch_engine: AsyncEngine
) -> None:
    await _run("head", scratch_url)
    assert {"api_keys", "usage_events", "alembic_version"} <= await _tables(scratch_engine)

    await _run("base", scratch_url, direction="downgrade")  # every migration is reversible
    assert await _tables(scratch_engine) == {"alembic_version"}

    await _run("head", scratch_url)
    assert {"api_keys", "usage_events"} <= await _tables(scratch_engine)


async def test_models_and_migrations_do_not_drift(scratch_url: URL) -> None:
    await _run("head", scratch_url)

    # `alembic check` runs autogenerate through the real env.py and raises on any difference:
    # a model changed without a migration, or a migration the models don't match.
    await asyncio.to_thread(command.check, migrate.alembic_config(scratch_url))


async def test_readiness_reports_a_schema_behind_head(
    scratch_url: URL, scratch_engine: AsyncEngine
) -> None:
    check = SchemaCheck(scratch_engine, expected=migrate.head_revision())

    with pytest.raises(SchemaNotAtHeadError):
        await check.check()  # empty database: never migrated

    await _run("head", scratch_url)
    await check.check()

    # Newer code (expecting a later migration) deployed before migrating: still not ready.
    with pytest.raises(SchemaNotAtHeadError):
        await SchemaCheck(scratch_engine, expected="9999").check()


def test_cli_upgrades_and_reports_the_current_revision(
    scratch_url: URL, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LEXIS_DATABASE_URL", scratch_url.render_as_string(hide_password=False))
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "unused")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")

    assert migrate.main(["upgrade"]) == 0
    assert "Running upgrade 0001 -> 0002" in capsys.readouterr().err  # operators see what ran
    assert migrate.main(["current"]) == 0
    assert migrate.head_revision() in capsys.readouterr().out

    assert migrate.main(["downgrade", "base"]) == 0
    assert migrate.main(["current"]) == 0
    assert migrate.head_revision() not in capsys.readouterr().out


# --- constraints, on the migrated test database ------------------------------------------


def _key(public_id: str = "abcd1234efgh5678") -> ApiKey:
    return ApiKey(public_id=public_id, name="test", secret_hash=b"\x00" * 32)


def _usage(key: ApiKey, texts: int) -> UsageEvent:
    return UsageEvent(api_key_id=key.id, route="/v1/x", texts=texts, status=200, request_id="r")


async def test_public_ids_are_unique(db_session: AsyncSession) -> None:
    db_session.add_all([_key(), _key()])

    with pytest.raises(IntegrityError, match="uq_api_keys_public_id"):
        await db_session.flush()


async def test_usage_cannot_be_negative(db_session: AsyncSession) -> None:
    key = _key()
    db_session.add(key)
    await db_session.flush()
    db_session.add(_usage(key, texts=-1))

    with pytest.raises(IntegrityError, match="ck_usage_events_texts_non_negative"):
        await db_session.flush()


async def test_a_key_with_usage_history_cannot_be_deleted(db_session: AsyncSession) -> None:
    key = _key()
    db_session.add(key)
    await db_session.flush()
    db_session.add(_usage(key, texts=3))
    await db_session.flush()

    with pytest.raises(IntegrityError, match="fk_usage_events_api_key_id_api_keys"):
        await db_session.execute(delete(ApiKey).where(ApiKey.id == key.id))


async def test_defaults_are_set_by_the_database(db_session: AsyncSession) -> None:
    key = _key()
    db_session.add(key)
    await db_session.flush()
    await db_session.refresh(key)

    assert key.created_at.tzinfo is not None  # timestamptz, set by now()
    assert (key.last_used_at, key.revoked_at) == (None, None)


async def test_a_key_rate_limit_must_be_positive(db_session: AsyncSession) -> None:
    key = _key()
    key.rate_limit = 0
    db_session.add(key)

    with pytest.raises(IntegrityError, match="ck_api_keys_rate_limit_positive"):
        await db_session.flush()


async def test_a_key_monthly_quota_must_be_positive(db_session: AsyncSession) -> None:
    key = _key()
    key.monthly_quota = 0
    db_session.add(key)

    with pytest.raises(IntegrityError, match="ck_api_keys_monthly_quota_positive"):
        await db_session.flush()
