"""Monthly quotas: check, charge and record texts processed per API key (issue #43, ADR 0024).

Endpoints that process texts (M4) wrap the work in `charge`:

    async def classify(body: ClassifyRequest, quota: QuotaDep) -> ...:
        async with quota.charge(texts=len(body.texts)):
            result = run_the_model(body.texts)
        return result

1. **Reserve** before the work: the Redis counter grows by `texts` only if they fit under the
   key's monthly limit; otherwise `QuotaExceededError` (429), and nothing is processed or recorded.
2. **Record** after it: one `usage_events` row (route template, texts, status, request id) in
   the request's session, committed. That table is the source of truth.
3. **On failure** the reservation is given back and the event is recorded with the error status
   (2xx events are the only ones that count).

Redis unavailable: the month's usage is summed in Postgres instead. Slower and not atomic (two
concurrent requests can both fit), but a Redis outage neither stops the API nor lifts the quotas.
"""

import math
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

import structlog
from fastapi import Depends, Request
from redis.exceptions import RedisError
from starlette.exceptions import HTTPException

from lexis.api.dependencies import SettingsDep
from lexis.api.errors import LexisError, QuotaExceededError
from lexis.api.request_id import get_request_id
from lexis.auth.dependencies import Principal, PrincipalDep
from lexis.core.clock import to_datetime, to_ms
from lexis.core.settings import Settings
from lexis.db.session import SessionDep
from lexis.quota.months import Month
from lexis.quota.repository import UsageRepository
from lexis.quota.store import QuotaStore, Reservation

log = structlog.get_logger("lexis.quota")


@dataclass(frozen=True)
class QuotaStatus:
    limit: int
    used: int
    remaining: int
    resets_at: datetime


class QuotaService:
    """One request's view of its key's quota. Built per request by `get_quota`."""

    def __init__(
        self,
        *,
        store: QuotaStore,
        usage: UsageRepository,
        settings: Settings,
        principal: Principal,
        route: str,
        request_id: str,
    ) -> None:
        self.store = store
        self.usage = usage
        self.principal = principal
        self.route = route
        self.request_id = request_id
        self.limit = principal.monthly_quota or settings.quota_texts_per_month

    async def _reserve(self, month: Month, texts: int) -> tuple[Reservation, bool]:
        """The reservation, and whether Redis holds it (so a failure must give it back)."""
        subject = self.principal.public_id
        try:
            reserved = await self.store.reserve(subject, month, texts=texts, limit=self.limit)
            if reserved is None:  # first use this month, or Redis lost the counter
                seed = await self.usage.texts_used(self.principal.key_id, month)
                reserved = await self.store.reserve_seeded(
                    subject, month, texts=texts, limit=self.limit, seed=seed
                )
                log.info("quota_counter_seeded", month=month.key, used=seed)
        except RedisError as error:
            log.warning("quota_counter_unavailable", error=type(error).__name__)
            used = await self.usage.texts_used(self.principal.key_id, month)
            fits = used + texts <= self.limit
            return Reservation(allowed=fits, used=used + texts if fits else used), False
        return reserved, reserved.allowed

    async def status(self) -> QuotaStatus:
        """This month's usage, without charging anything."""
        month = Month.containing(self.store.clock())
        reserved, _ = await self._reserve(month, texts=0)
        return QuotaStatus(
            limit=self.limit,
            used=reserved.used,
            remaining=max(self.limit - reserved.used, 0),
            resets_at=month.end,
        )

    @asynccontextmanager
    async def charge(self, *, texts: int) -> AsyncGenerator[None]:
        """Reserve `texts`, run the block, record the outcome (see the module docstring)."""
        if texts < 1:
            raise ValueError("charge at least one text")  # request validation guarantees it
        now = self.store.clock()
        month = Month.containing(now)
        reserved, held_in_redis = await self._reserve(month, texts)
        if not reserved.allowed:
            raise self._exceeded(reserved, texts, month, now)

        status = 500  # unless the block finishes or raises an HTTP error
        try:
            yield
            status = 200
        except (HTTPException, LexisError) as error:
            status = error.status_code
            raise
        finally:
            session = self.usage.session
            if status != 200:
                await session.rollback()  # the endpoint's own unfinished writes
                if held_in_redis:
                    await self._refund(month, texts)
            await self.usage.add(
                api_key_id=self.principal.key_id,
                occurred_at=to_datetime(now),  # the instant that chose the month
                route=self.route,
                texts=texts,
                status=status,
                request_id=self.request_id,
            )
            await session.commit()

    async def _refund(self, month: Month, texts: int) -> None:
        try:
            await self.store.refund(self.principal.public_id, month, texts=texts)
        except RedisError as error:  # the counter stays high until it's rebuilt
            log.warning("quota_refund_failed", error=type(error).__name__, texts=texts)

    def _exceeded(
        self, reserved: Reservation, texts: int, month: Month, now: int
    ) -> QuotaExceededError:
        log.info("quota_exceeded", used=reserved.used, limit=self.limit, texts=texts)
        resets_at = f"{month.end:%Y-%m-%dT%H:%M:%SZ}"
        return QuotaExceededError(
            f"Monthly quota exceeded: {reserved.used} of {self.limit} texts used; this request "
            f"needs {texts}. The quota resets at {resets_at}.",
            retry_after_s=math.ceil((to_ms(month.end) - now) / 1000),
        )


def get_quota_store(request: Request) -> QuotaStore:
    store: QuotaStore = request.app.state.quota_store  # built by create_app
    return store


def get_quota(
    request: Request,
    principal: PrincipalDep,
    session: SessionDep,
    settings: SettingsDep,
    store: Annotated[QuotaStore, Depends(get_quota_store)],
) -> QuotaService:
    # The route *template* (`/v1/classify/{task}`), as in the access log (bug 0005).
    route: str = request.scope["route"].path
    return QuotaService(
        store=store,
        usage=UsageRepository(session),
        settings=settings,
        principal=principal,
        route=route,
        request_id=get_request_id(request),
    )


QuotaDep = Annotated[QuotaService, Depends(get_quota)]
