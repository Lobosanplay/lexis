"""Quota months: UTC calendar months (issue #43, ADR 0024).

UTC, not the server's or the client's time zone: every instance and every client agrees on when
a month ends, and the boundary never moves with daylight saving time.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from lexis.core.clock import to_datetime


@dataclass(frozen=True)
class Month:
    start: datetime  # first instant, inclusive
    end: datetime  # first instant of the next month, exclusive: when the quota resets

    @classmethod
    def containing(cls, now_ms: int) -> "Month":
        now = to_datetime(now_ms)
        start = datetime(now.year, now.month, 1, tzinfo=UTC)
        end = datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)
        return cls(start=start, end=end)

    @property
    def key(self) -> str:
        """`2027-01`: part of the Redis key."""
        return f"{self.start:%Y-%m}"
