"""Queries for API keys (issue #39, ADR 0018/0020). Flushes, never commits."""

from sqlalchemy import select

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
