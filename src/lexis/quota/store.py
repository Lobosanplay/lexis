"""Monthly usage counters in Redis (issue #43, ADR 0024).

One counter per key and month, `lexis:quota:{<public_id>}:2027-01`, holding the texts processed
so far. Redis is a fast, atomic *copy*: the `usage_events` table in Postgres is the truth, and a
lost counter is rebuilt from it ("seeded").

The script never invents a missing counter: it reports it, the caller sums the month's usage in
Postgres, and calls again with that sum as the seed (`SET NX`: if another request seeded it
meanwhile, that value wins).
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import cast

from redis.asyncio import Redis

from lexis.core.clock import Clock, system_clock, to_ms
from lexis.quota.months import Month

# How long a month's counter outlives the month: late requests and inspection, then it's gone.
KEEP_AFTER_MONTH = timedelta(days=7)

# KEYS: the month's counter. ARGV: texts, limit, [seed, ttl in seconds].
# Returns {status, used}: status 1 = reserved, 0 = over the limit (nothing added),
# -1 = no counter and no seed given.
_RESERVE = """
local texts = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local used = redis.call('GET', KEYS[1])
if not used then
  if not ARGV[3] then
    return {-1, 0}
  end
  redis.call('SET', KEYS[1], ARGV[3], 'EX', ARGV[4])
  used = ARGV[3]
end
used = tonumber(used)
if used + texts > limit then
  return {0, used}
end
return {1, redis.call('INCRBY', KEYS[1], texts)}
"""


@dataclass(frozen=True)
class Reservation:
    allowed: bool
    used: int  # texts counted this month, including this request if allowed


class QuotaStore:
    def __init__(self, redis: Redis, *, clock: Clock = system_clock, prefix: str = "lexis:quota"):
        self.redis = redis
        self.clock = clock
        self.prefix = prefix
        self._script = redis.register_script(_RESERVE)

    def _key(self, subject: str, month: Month) -> str:
        return f"{self.prefix}:{{{subject}}}:{month.key}"  # {…}: Redis Cluster hash tag

    async def _run(self, subject: str, month: Month, args: list[int]) -> tuple[int, int]:
        # Script.__call__ has no return annotation in redis-py (pyright infers Awaitable);
        # the script above always returns two integers.
        status, used = cast(
            list[int], await self._script(keys=[self._key(subject, month)], args=args)
        )
        return status, used

    async def reserve(
        self, subject: str, month: Month, *, texts: int, limit: int
    ) -> Reservation | None:
        """Add `texts` if they fit under `limit`. None if the counter doesn't exist yet."""
        status, used = await self._run(subject, month, [texts, limit])
        if status == -1:
            return None
        return Reservation(allowed=status == 1, used=used)

    async def reserve_seeded(
        self, subject: str, month: Month, *, texts: int, limit: int, seed: int
    ) -> Reservation:
        """Like `reserve`, creating a missing counter at `seed` (the usage from Postgres)."""
        ttl_ms = to_ms(month.end + KEEP_AFTER_MONTH) - self.clock()
        ttl_s = -(-ttl_ms // 1000)  # rounded up
        status, used = await self._run(subject, month, [texts, limit, seed, ttl_s])
        return Reservation(allowed=status == 1, used=used)

    async def refund(self, subject: str, month: Month, *, texts: int) -> None:
        """Give back texts reserved for a request that failed."""
        await self.redis.decrby(self._key(subject, month), texts)
