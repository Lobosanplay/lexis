"""Repository base (ADR 0018).

A repository wraps the queries for one aggregate (e.g. API keys). It receives the request's
session, may `flush()` (to get generated ids or surface constraint errors early) but never
commits: the caller owns the transaction, so several repository calls can commit atomically.

    class ApiKeyRepository(Repository):
        async def by_public_id(self, public_id: str) -> ApiKey | None:
            return await self.session.scalar(select(ApiKey).where(ApiKey.public_id == public_id))
"""

from sqlalchemy.ext.asyncio import AsyncSession


class Repository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
