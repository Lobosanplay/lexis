"""Queries for API keys (issue #39, ADR 0018/0020). Flushes, never commits."""

from datetime import datetime

from sqlalchemy import func, or_, select, update

from lexis.auth.models import ApiKey
from lexis.db.repository import Repository


class ApiKeyRepository(Repository):
    async def add(self, *, public_id: str, name: str, secret_hash: bytes) -> ApiKey:
        """Store a key's hash (never its secret). Raises IntegrityError on a public_id clash."""
        key = ApiKey(public_id=public_id, name=name, secret_hash=secret_hash)
        self.session.add(key)
        await self.session.flush()
        return key

    async def by_public_id(self, public_id: str) -> ApiKey | None:
        """The key with this public id, revoked or not (callers decide what revoked means)."""
        return await self.session.scalar(select(ApiKey).where(ApiKey.public_id == public_id))

    async def touch_last_used(self, key_id: int, *, cutoff: datetime) -> datetime | None:
        """Set `last_used_at = now()` if it's unset or older than `cutoff`; return the new value.

        The condition is in the UPDATE itself, so concurrent requests that all saw a stale value
        write once: the others match no row and get `None`.
        """
        statement = (
            update(ApiKey)
            .where(
                ApiKey.id == key_id,
                or_(ApiKey.last_used_at.is_(None), ApiKey.last_used_at < cutoff),
            )
            .values(last_used_at=func.now())
            .returning(ApiKey.last_used_at)
        )
        return await self.session.scalar(statement)
