"""Queries for API keys (issue #39, ADR 0018/0020). Flushes, never commits."""

from datetime import datetime

from sqlalchemy import func, or_, select, tuple_, update

from lexis.auth.models import ApiKey
from lexis.db.repository import Repository


class ApiKeyRepository(Repository):
    async def add(
        self,
        *,
        public_id: str,
        name: str,
        secret_hash: bytes,
        rate_limit: int | None = None,
        monthly_quota: int | None = None,
    ) -> ApiKey:
        """Store a key's hash (never its secret). Raises IntegrityError on a public_id clash."""
        key = ApiKey(
            public_id=public_id,
            name=name,
            secret_hash=secret_hash,
            rate_limit=rate_limit,
            monthly_quota=monthly_quota,
        )
        self.session.add(key)
        await self.session.flush()
        return key

    async def by_public_id(self, public_id: str) -> ApiKey | None:
        """The key with this public id, revoked or not (callers decide what revoked means)."""
        return await self.session.scalar(select(ApiKey).where(ApiKey.public_id == public_id))

    async def list_page(self, *, limit: int, after: ApiKey | None = None) -> list[ApiKey]:
        """Up to `limit` keys, newest first, starting after `after` (keyset pagination).

        Ordered by (created_at, id) descending: `id` breaks ties between keys created in the same
        transaction (same `now()`). Keyset, not OFFSET: pages stay correct while keys are added,
        and the database seeks straight to the cursor instead of counting skipped rows.
        """
        statement = select(ApiKey).order_by(ApiKey.created_at.desc(), ApiKey.id.desc()).limit(limit)
        if after is not None:
            statement = statement.where(
                tuple_(ApiKey.created_at, ApiKey.id) < tuple_(after.created_at, after.id)
            )
        return list(await self.session.scalars(statement))

    async def revoke(self, public_id: str) -> ApiKey | None:
        """Revoke a key; idempotent. Returns the key, or None if the id is unknown.

        `coalesce` keeps the first revocation time on a retry, in one atomic UPDATE.
        """
        statement = (
            update(ApiKey)
            .where(ApiKey.public_id == public_id)
            .values(revoked_at=func.coalesce(ApiKey.revoked_at, func.now()))
            .returning(ApiKey)
            .execution_options(populate_existing=True)  # refresh an already-loaded object
        )
        return await self.session.scalar(statement)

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
