"""The sliding-window rate limiter against real Redis, with a controllable clock (#42, ADR 0023).

Time never really passes here: `FakeClock` is moved forward, so window boundaries and
`Retry-After` values are tested exactly, without sleeping.
"""

import asyncio

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from structlog.testing import capture_logs

from conftest import FakeClock
from lexis.ratelimit.limiter import Decision, RateLimiter, connect_redis

LIMIT = 10
WINDOW_S = 10


async def _hit(limiter: RateLimiter, subject: str = "key-a", limit: int = LIMIT) -> Decision:
    decision = await limiter.hit(subject, limit=limit, window_s=WINDOW_S)
    assert decision is not None  # Redis is up in these tests
    return decision


async def _hits(limiter: RateLimiter, n: int, subject: str = "key-a") -> list[Decision]:
    return [await _hit(limiter, subject) for _ in range(n)]


# --- the limit itself ----------------------------------------------------------------------


async def test_requests_up_to_the_limit_are_allowed_and_the_next_is_not(
    rate_limiter: RateLimiter,
) -> None:
    decisions = await _hits(rate_limiter, LIMIT + 1)

    assert [d.allowed for d in decisions] == [True] * LIMIT + [False]
    # Just below the limit one request is left, at the limit none.
    assert [d.remaining for d in decisions] == [9, 8, 7, 6, 5, 4, 3, 2, 1, 0, 0]
    assert decisions[-1].retry_after_s > 0
    assert all(d.retry_after_s == 0 for d in decisions[:-1])
    assert all(d.limit == LIMIT for d in decisions)


async def test_a_limit_of_one_allows_exactly_one(rate_limiter: RateLimiter) -> None:
    assert (await _hit(rate_limiter, limit=1)).allowed
    assert not (await _hit(rate_limiter, limit=1)).allowed


async def test_each_subject_has_its_own_counter(rate_limiter: RateLimiter) -> None:
    await _hits(rate_limiter, LIMIT, subject="key-a")

    assert not (await _hit(rate_limiter, subject="key-a")).allowed
    assert (await _hit(rate_limiter, subject="key-b")).allowed


async def test_rejected_requests_are_not_counted(
    rate_limiter: RateLimiter, clock: FakeClock
) -> None:
    await _hits(rate_limiter, LIMIT)
    first_rejection = await _hit(rate_limiter)
    for _ in range(50):  # a client hammering while limited
        await _hit(rate_limiter)

    clock.advance(first_rejection.retry_after_s)

    assert (await _hit(rate_limiter)).allowed  # the retry storm didn't extend the wait


async def test_concurrent_requests_cannot_overshoot_the_limit(rate_limiter: RateLimiter) -> None:
    # Read-check-increment happens in one Lua script: no two requests see the same count.
    decisions = await asyncio.gather(*(_hit(rate_limiter) for _ in range(LIMIT + 20)))

    assert sum(d.allowed for d in decisions) == LIMIT


# --- the sliding window ----------------------------------------------------------------------


async def test_the_previous_window_counts_in_proportion_to_its_overlap(
    rate_limiter: RateLimiter, clock: FakeClock
) -> None:
    await _hits(rate_limiter, LIMIT)  # all at the start of window 0

    clock.advance(WINDOW_S)  # start of window 1: window 0 still overlaps 100%
    assert not (await _hit(rate_limiter)).allowed

    clock.advance(WINDOW_S / 2)  # halfway: window 0 counts 10 x 0.5 = 5
    decisions = await _hits(rate_limiter, 6)
    assert [d.allowed for d in decisions] == [True] * 5 + [False]
    assert [d.remaining for d in decisions] == [4, 3, 2, 1, 0, 0]  # the weight counts here too


async def test_two_windows_later_the_full_limit_is_back(
    rate_limiter: RateLimiter, clock: FakeClock
) -> None:
    await _hits(rate_limiter, LIMIT + 1)

    clock.advance(2 * WINDOW_S)

    decisions = await _hits(rate_limiter, LIMIT + 1)
    assert [d.allowed for d in decisions] == [True] * LIMIT + [False]


async def test_a_fixed_window_burst_at_the_boundary_is_not_allowed(
    rate_limiter: RateLimiter, clock: FakeClock
) -> None:
    # The flaw of fixed windows: 10 at the end of one window + 10 at the start of the next
    # would be 20 in one second. The sliding window still sees the first 10.
    clock.advance(WINDOW_S - 0.5)
    await _hits(rate_limiter, LIMIT)
    clock.advance(1)  # 0.5 s into the next window

    assert not (await _hit(rate_limiter)).allowed


# --- Retry-After is exact ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("earlier", "offset_s", "expected_wait_s"),
    [
        # Limited by the current window: 10 now, so wait into the next window until they
        # weigh 9 or less (10 s to the end + 1 s).
        (0, 0, 11),
        # Limited by the previous window's weight: 2 earlier requests weigh 1.4 at 3 s into
        # the next window; with 8 more, the 9th must wait until they weigh 1 or less.
        (2, WINDOW_S + 3, 2),
        # Not a whole number of seconds: 2 requests weigh 1.3 at 3.5 s; the wait is 1.5 s,
        # rounded *up* (rounding down would send the client back too early).
        (2, WINDOW_S + 3.5, 2),
    ],
)
async def test_waiting_retry_after_is_enough_and_one_second_less_is_not(
    rate_limiter: RateLimiter,
    clock: FakeClock,
    earlier: int,
    offset_s: float,
    expected_wait_s: int,
) -> None:
    await _hits(rate_limiter, earlier)
    clock.advance(offset_s)
    await _hits(rate_limiter, LIMIT)  # whatever is left now
    rejected = await _hit(rate_limiter)
    assert not rejected.allowed
    assert rejected.retry_after_s == expected_wait_s
    start = clock.now_ms

    clock.now_ms = start + (rejected.retry_after_s - 1) * 1000
    assert not (await _hit(rate_limiter)).allowed

    clock.now_ms = start + rejected.retry_after_s * 1000
    assert (await _hit(rate_limiter)).allowed


async def test_retry_after_is_rounded_up_to_at_least_one_second(
    rate_limiter: RateLimiter, clock: FakeClock
) -> None:
    await _hits(rate_limiter, LIMIT)
    # 1 ms before window 0 stops counting: it weighs 10 x 1/10000 = 0.001 request.
    clock.advance(2 * WINDOW_S - 0.001)

    decisions = await _hits(rate_limiter, LIMIT)

    # 9 + 0.001 used: a 10th would exceed the limit, for 1 more millisecond.
    assert [d.allowed for d in decisions] == [True] * 9 + [False]
    assert decisions[-1].retry_after_s == 1  # never 0: clients would retry at once


# --- Redis housekeeping and failure ------------------------------------------------------------


async def test_counters_are_named_by_subject_and_expire_after_two_windows(
    rate_limiter: RateLimiter, redis_client: Redis, rate_limit_prefix: str
) -> None:
    await _hit(rate_limiter, subject="AbCdEfGh12345678")

    # The public id, never a secret. {...} is a Redis Cluster hash tag: both windows of a
    # subject land on the same node, which a multi-key script needs there.
    # 180000000 = the fake clock's start / 10 s: the window number.
    key = f"{rate_limit_prefix}:{{AbCdEfGh12345678}}:180000000"
    assert await redis_client.exists(key) == 1
    ttl_ms = await redis_client.pttl(key)
    assert 0 < ttl_ms <= 2 * WINDOW_S * 1000  # needed for one more window, then gone


async def test_an_unreachable_redis_lets_requests_through(clock: FakeClock) -> None:
    # Built like the app's client (no retries); port 1: nothing listens, refused at once.
    unreachable = connect_redis(SecretStr("redis://127.0.0.1:1/0"), timeout_s=0.25)
    limiter = RateLimiter(unreachable, clock=clock, prefix="unused")

    with capture_logs() as logs:
        decision = await limiter.hit("key-a", limit=LIMIT, window_s=WINDOW_S)

    assert decision is None  # fail open: the caller serves the request (ADR 0023)
    assert [e["event"] for e in logs] == ["rate_limit_unavailable"]
    assert logs[0]["log_level"] == "warning"
    await unreachable.aclose()
