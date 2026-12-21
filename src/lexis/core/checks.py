"""Readiness checks for Postgres and Redis (ADR 0010, ADR 0011, ADR 0018).

Postgres is checked through the app's own connection pool, so `/ready` proves the pool the
requests use can hand out a working connection (and reuses it instead of reconnecting).
Redis still opens a short-lived connection until M2 adds a shared client (#42).
"""

from dataclasses import dataclass

import redis.asyncio as aioredis
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True)
class PostgresCheck:
    engine: AsyncEngine
    name: str = "postgres"

    async def check(self) -> None:
        # The context manager returns the connection to the pool, or discards it if the check
        # failed or was cancelled by the readiness timeout (tested in test_database.py).
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))


@dataclass(frozen=True)
class RedisCheck:
    dsn: SecretStr
    name: str = "redis"

    async def check(self) -> None:
        client = aioredis.from_url(self.dsn.get_secret_value())
        try:
            # redis-py annotates ping()'s return but not its **kwargs (upstream gap, no stubs).
            await client.ping()  # pyright: ignore[reportUnknownMemberType]
        finally:
            await client.aclose()
