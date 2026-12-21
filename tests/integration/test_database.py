"""The database layer against real Postgres (issue #37, ADR 0018).

Needs `podman compose up -d --wait`.
"""

import asyncio

import pytest
from db_test_model import NoteRepository
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import AsyncAdaptedQueuePool

from lexis.core.settings import Settings
from lexis.db.engine import create_engine


@pytest.mark.parametrize("run", [1, 2])
async def test_each_test_starts_with_an_empty_database(db_session: AsyncSession, run: int) -> None:
    # Both runs insert the same unique slug and commit. If a row leaked from the other run
    # (in either order), the insert would violate the unique constraint or the count would be 2.
    notes = NoteRepository(db_session)

    await notes.add("same-slug")
    await db_session.commit()

    assert await notes.count() == 1


async def test_a_rollback_in_the_code_under_test_keeps_earlier_committed_data(
    db_session: AsyncSession,
) -> None:
    # Code under test commits, then hits a constraint error and rolls back (as error handling
    # will in M2). Only the work since the commit must be undone; with SQLAlchemy's default
    # join mode the rollback would end the *outer* test transaction instead.
    notes = NoteRepository(db_session)
    await notes.add("kept")
    await db_session.commit()

    with pytest.raises(IntegrityError):
        await notes.add("kept")  # duplicate slug
    await db_session.rollback()

    assert await notes.count() == 1


async def test_the_test_session_is_configured_like_the_apps(
    db_session: AsyncSession, app: FastAPI
) -> None:
    # The fixture builds its own session (it must bind to the test transaction); keep the
    # options that change behaviour identical to production's.
    production = app.state.sessionmaker.kw

    assert db_session.sync_session.expire_on_commit is production["expire_on_commit"]


async def test_repositories_flush_without_committing(db_session: AsyncSession) -> None:
    note = await NoteRepository(db_session).add("flushed")

    assert note.id is not None  # flush assigned the primary key
    assert db_session.in_transaction()


async def test_statement_timeout_cancels_slow_queries(settings: Settings) -> None:
    engine = create_engine(settings.model_copy(update={"db_statement_timeout_ms": 100}))
    try:
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError, match="statement timeout"):
                await connection.execute(text("SELECT pg_sleep(2)"))
    finally:
        await engine.dispose()


async def test_ready_reuses_the_pool_and_returns_connections(
    app: FastAPI, client: AsyncClient
) -> None:
    for _ in range(3):
        assert (await client.get("/ready")).status_code == 200

    pool = app.state.engine.pool
    assert pool.checkedout() == 0  # every probe gave its connections back
    # The postgres and schema checks run concurrently, one connection each: three probes
    # reused those two instead of opening six.
    assert pool.checkedin() == 2


async def test_a_timed_out_check_still_releases_its_connection(settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        with pytest.raises(TimeoutError):
            async with engine.connect() as connection:
                await asyncio.wait_for(connection.execute(text("SELECT pg_sleep(2)")), 0.1)
        pool = engine.pool
        assert isinstance(pool, AsyncAdaptedQueuePool)
        assert pool.checkedout() == 0
    finally:
        await engine.dispose()
