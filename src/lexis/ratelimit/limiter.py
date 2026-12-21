"""Sliding-window-counter rate limiter on Redis (issue #42, ADR 0023).

Two fixed-window counters per subject: the current window and the previous one. The previous
counts in proportion to how much of it still overlaps the sliding window that ends now:

    used = previous * (window - elapsed) / window + current

Everything happens in one Lua script, which Redis runs atomically: concurrent requests can't
both read the same count and both get in. Rejected requests aren't counted, so a client that
waits `Retry-After` gets through on time however often it retried meanwhile.

The arithmetic is in integer milliseconds, multiplied through by `window` so there is no
division until the final `floor` (exact, no float rounding on the boundaries).

Redis unavailable: `hit` returns None and the caller serves the request (fail open, ADR 0023).
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import redis.asyncio as aioredis
import structlog
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

log = structlog.get_logger("lexis.ratelimit")

Clock = Callable[[], int]
"""Current Unix time in milliseconds. Tests pass a controllable one."""


def system_clock() -> int:
    return time.time_ns() // 1_000_000


def connect_redis(dsn: SecretStr, *, timeout_s: float) -> Redis:
    """A Redis client for the limiter. Lazy: nothing connects until the first command.

    No retries: redis-py retries 3 times with backoff by default, seconds per request while
    Redis is down. With fail open a retry only delays the request (ADR 0023).
    """
    return aioredis.from_url(
        dsn.get_secret_value(),
        socket_timeout=timeout_s,
        socket_connect_timeout=timeout_s,
        retry=Retry(NoBackoff(), retries=0),
    )


# KEYS: current window counter, previous window counter.
# ARGV: now (ms), window (ms), limit.
# Returns {allowed (1/0), remaining, wait in ms (0 if allowed)}.
_SLIDING_WINDOW = """
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local elapsed = now % window
local overlap = window - elapsed  -- ms of the previous window still inside the sliding window
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local previous = tonumber(redis.call('GET', KEYS[2]) or '0')

-- used * window, kept integral: previous * overlap + current * window
if previous * overlap + (current + 1) * window <= limit * window then
  current = redis.call('INCR', KEYS[1])
  if current == 1 then
    -- Needed during this window and the next (as "previous"), then never again.
    redis.call('PEXPIRE', KEYS[1], 2 * window)
  end
  local remaining = math.floor((limit * window - previous * overlap) / window) - current
  return {1, math.max(remaining, 0), 0}
end

local wait
if current + 1 <= limit then
  -- Only the previous window's weight is in the way: wait until it fades enough.
  -- previous * (overlap - t) <= (limit - current - 1) * window
  wait = overlap - math.floor((limit - current - 1) * window / previous)
else
  -- This window alone is full. In the next one it becomes "previous"; wait until
  -- current * (window - e) + window <= limit * window, at e ms into that window.
  wait = overlap + window - math.floor((limit - 1) * window / current)
end
return {0, 0, wait}
"""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    limit: int
    remaining: int  # requests still allowed right now
    window_s: int  # the policy window
    retry_after_s: int  # 0 when allowed; otherwise whole seconds, rounded up (so at least 1)


class RateLimiter:
    def __init__(self, redis: Redis, *, clock: Clock = system_clock, prefix: str = "lexis:rl"):
        self.redis = redis
        self.clock = clock
        self.prefix = prefix
        # EVALSHA, falling back to EVAL (which caches the script) the first time.
        self._script = redis.register_script(_SLIDING_WINDOW)

    def _key(self, subject: str, window_number: int) -> str:
        # {subject} is a Redis Cluster hash tag: both windows of a subject live on one node,
        # which a multi-key script requires there.
        return f"{self.prefix}:{{{subject}}}:{window_number}"

    async def hit(self, subject: str, *, limit: int, window_s: int) -> Decision | None:
        """Count one request for `subject` if it's within `limit` per `window_s` seconds.

        Returns None if Redis can't be reached (the request should be served).
        """
        now = self.clock()
        window_ms = window_s * 1000
        number = now // window_ms
        try:
            # Script.__call__ has no return annotation in redis-py (pyright infers Awaitable);
            # the script above always returns three integers.
            result = cast(
                list[int],
                await self._script(
                    keys=[self._key(subject, number), self._key(subject, number - 1)],
                    args=[now, window_ms, limit],
                ),
            )
        except RedisError as error:
            log.warning("rate_limit_unavailable", error=type(error).__name__)
            return None
        allowed, remaining, wait_ms = result
        return Decision(
            allowed=bool(allowed),
            limit=limit,
            remaining=remaining,
            window_s=window_s,
            # A rejection always waits at least 1 ms, so this is at least 1 s.
            retry_after_s=0 if allowed else math.ceil(wait_ms / 1000),
        )
