"""The async SQLAlchemy engine (ADR 0018).

One engine per app, created by `create_app` and disposed at shutdown. Creating it opens no
connection: the pool connects on first use (e.g. the first `/ready`).
"""

from pydantic import SecretStr
from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from lexis.core.settings import Settings

ASYNC_DRIVER = "postgresql+asyncpg"
# "postgres://" is what Fly.io and Heroku hand out; SQLAlchemy only knows "postgresql".
_POSTGRES_SCHEMES = frozenset({"postgres", "postgresql", ASYNC_DRIVER})


def async_database_url(dsn: SecretStr) -> URL:
    """Parse a Postgres DSN and select the asyncpg driver.

    A `URL` object keeps the password out of `str()`/`repr()` (rendered as `***`).
    """
    url = make_url(dsn.get_secret_value())
    if url.drivername not in _POSTGRES_SCHEMES:
        raise ValueError(f"Lexis needs a PostgreSQL URL, got scheme {url.drivername!r}")
    return url.set(drivername=ASYNC_DRIVER)


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        async_database_url(settings.database_dsn()),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        # Fail fast instead of queueing forever when every connection is busy.
        pool_timeout=settings.db_pool_timeout_s,
        # Test each connection before use: a restarted Postgres doesn't break requests.
        pool_pre_ping=True,
        connect_args={
            "server_settings": {
                # Postgres itself cancels runaway queries, so one can't hold a connection forever.
                "statement_timeout": str(settings.db_statement_timeout_ms),
                "application_name": "lexis",  # visible in pg_stat_activity
            }
        },
    )
