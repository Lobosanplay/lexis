"""Alembic environment: how migrations connect and what they compare against (ADR 0019).

Runs for every Alembic command. The URL comes from `config.attributes["url"]` (set by
`lexis.db.migrate.alembic_config`) or else from `Settings`; never from a config file.
"""

import asyncio

from alembic import context
from sqlalchemy import URL, Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from lexis.core.settings import Settings
from lexis.db.engine import async_database_url
from lexis.db.models import metadata

config = context.config


def _url() -> URL:
    url: URL | None = config.attributes.get("url")
    return url if url is not None else async_database_url(Settings().database_dsn())


def _configure_and_run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=metadata,
        compare_type=True,  # a changed column type shows up in autogenerate
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    # NullPool: a migration run is one short-lived process, nothing to keep open.
    engine = create_async_engine(_url(), poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_configure_and_run)
    await engine.dispose()


if context.is_offline_mode():
    # `--sql` mode: render SQL for review instead of executing it.
    context.configure(url=_url(), target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    asyncio.run(_run_online())
