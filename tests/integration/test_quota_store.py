"""The Redis quota counter on its own: atomicity, seeding, expiry (issue #43, ADR 0024)."""

import asyncio

from redis.asyncio import Redis

from conftest import FakeClock
from lexis.quota.months import Month
from lexis.quota.store import QuotaStore, Reservation

LIMIT = 10


async def _seeded(store: QuotaStore, month: Month, used: int = 0) -> None:
    await store.reserve_seeded("key-a", month, texts=0, limit=LIMIT, seed=used)


async def test_an_unknown_counter_reports_missing_instead_of_guessing(
    quota_store: QuotaStore, clock: FakeClock
) -> None:
    month = Month.containing(clock())

    assert await quota_store.reserve("key-a", month, texts=1, limit=LIMIT) is None


async def test_a_seeded_counter_reserves_until_the_limit(
    quota_store: QuotaStore, clock: FakeClock
) -> None:
    month = Month.containing(clock())
    await _seeded(quota_store, month, used=7)

    results = [await quota_store.reserve("key-a", month, texts=1, limit=LIMIT) for _ in range(4)]

    assert results == [
        Reservation(allowed=True, used=8),
        Reservation(allowed=True, used=9),
        Reservation(allowed=True, used=10),  # exactly at the limit is allowed
        Reservation(allowed=False, used=10),  # and nothing was added
    ]


async def test_seeding_never_overwrites_an_existing_counter(
    quota_store: QuotaStore, clock: FakeClock
) -> None:
    # Two requests that both found the counter missing both seed it: the second must not reset
    # what the first (and anything since) counted.
    month = Month.containing(clock())
    await _seeded(quota_store, month, used=3)
    await quota_store.reserve("key-a", month, texts=2, limit=LIMIT)

    late = await quota_store.reserve_seeded("key-a", month, texts=0, limit=LIMIT, seed=3)

    assert late.used == 5


async def test_concurrent_reservations_cannot_overshoot(
    quota_store: QuotaStore, clock: FakeClock
) -> None:
    month = Month.containing(clock())
    await _seeded(quota_store, month)

    results = await asyncio.gather(
        *(quota_store.reserve("key-a", month, texts=1, limit=LIMIT) for _ in range(LIMIT + 15))
    )

    assert sum(r is not None and r.allowed for r in results) == LIMIT


async def test_a_refund_gives_texts_back(quota_store: QuotaStore, clock: FakeClock) -> None:
    month = Month.containing(clock())
    await _seeded(quota_store, month, used=4)

    await quota_store.refund("key-a", month, texts=3)

    assert await quota_store.reserve("key-a", month, texts=0, limit=LIMIT) == Reservation(
        allowed=True, used=1
    )


async def test_counters_are_per_month_named_by_subject_and_expire_after_the_month(
    quota_store: QuotaStore, redis_client: Redis, clock: FakeClock, rate_limit_prefix: str
) -> None:
    month = Month.containing(clock())  # 2027-01, now = 2027-01-15T08:00Z
    await _seeded(quota_store, month)

    # Public id only, never a secret; {...}: Redis Cluster hash tag, as in the rate limiter.
    key = f"{rate_limit_prefix}:{{key-a}}:2027-01"
    assert await redis_client.exists(key) == 1
    # Kept 7 days past the month (late requests, inspection), then gone: Feb 8 00:00Z.
    seconds_left = (16 * 24 + 16) * 3600 + 7 * 24 * 3600  # Jan 15 08:00 -> Feb 1 -> Feb 8
    assert seconds_left - 2 <= await redis_client.ttl(key) <= seconds_left  # real seconds tick

    next_month = Month.containing(int(month.end.timestamp() * 1000))
    assert await quota_store.reserve("key-a", next_month, texts=1, limit=LIMIT) is None
