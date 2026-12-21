"""Usage events: the durable record behind quotas (issue #43, ADR 0024). Flushes, never commits."""

from datetime import datetime

from sqlalchemy import func, select

from lexis.auth.models import UsageEvent
from lexis.db.repository import Repository
from lexis.quota.months import Month


class UsageRepository(Repository):
    async def add(
        self,
        *,
        api_key_id: int,
        occurred_at: datetime,
        route: str,
        texts: int,
        status: int,
        request_id: str,
    ) -> None:
        self.session.add(
            UsageEvent(
                api_key_id=api_key_id,
                occurred_at=occurred_at,
                route=route,
                texts=texts,
                status=status,
                request_id=request_id,
            )
        )
        await self.session.flush()

    async def texts_used(self, api_key_id: int, month: Month) -> int:
        """Texts successfully processed (2xx) for this key in this month.

        Uses the index on (api_key_id, occurred_at): one range scan per key and month.
        """
        statement = select(func.coalesce(func.sum(UsageEvent.texts), 0)).where(
            UsageEvent.api_key_id == api_key_id,
            UsageEvent.occurred_at >= month.start,
            UsageEvent.occurred_at < month.end,
            UsageEvent.status.between(200, 299),
        )
        used = await self.session.scalar(statement)
        return int(used or 0)
