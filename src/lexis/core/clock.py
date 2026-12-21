"""The current time, injectable (issues #42, #43).

Code that makes time-based decisions (rate-limit windows, quota months) takes a `Clock`, so
tests move time forward instead of sleeping or waiting for a month to end.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

Clock = Callable[[], int]
"""Current Unix time in milliseconds."""


def system_clock() -> int:
    return time.time_ns() // 1_000_000


def to_datetime(ms: int) -> datetime:
    """A clock reading as an aware UTC datetime (integer arithmetic: no float rounding)."""
    return _EPOCH + timedelta(milliseconds=ms)


def to_ms(moment: datetime) -> int:
    return (moment - _EPOCH) // timedelta(milliseconds=1)


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
