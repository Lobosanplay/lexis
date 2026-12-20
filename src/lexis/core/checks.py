"""Readiness checks for Postgres and Redis (ADR 0010, ADR 0011).

Each probe opens a short-lived connection. That's simple and fine at probe frequency;
M2 replaces it with a check on the app's connection pool.
"""

from dataclasses import dataclass

import asyncpg
import redis.asyncio as aioredis
from pydantic import SecretStr


@dataclass(frozen=True)
class PostgresCheck:
    dsn: SecretStr
    name: str = "postgres"

    async def check(self) -> None:
        connection = await asyncpg.connect(self.dsn.get_secret_value())
        try:
            await connection.fetchval("SELECT 1")
        except BaseException:
            # Covers timeouts/cancellation too: drop the socket without awaiting a graceful close.
            connection.terminate()
            raise
        await connection.close()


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
