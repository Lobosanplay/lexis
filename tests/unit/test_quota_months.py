"""Quota months are UTC calendar months (issue #43, ADR 0024)."""

from datetime import UTC, datetime

import pytest

from lexis.quota.months import Month


def _ms(*args: int) -> int:
    return int(datetime(*args, tzinfo=UTC).timestamp() * 1000)


@pytest.mark.parametrize(
    ("now_ms", "start", "end", "key"),
    [
        (
            _ms(2027, 1, 15, 8),
            datetime(2027, 1, 1, tzinfo=UTC),
            datetime(2027, 2, 1, tzinfo=UTC),
            "2027-01",
        ),
        # The first and the last millisecond of a month belong to it.
        (
            _ms(2027, 1, 1),
            datetime(2027, 1, 1, tzinfo=UTC),
            datetime(2027, 2, 1, tzinfo=UTC),
            "2027-01",
        ),
        (
            _ms(2027, 2, 1) - 1,
            datetime(2027, 1, 1, tzinfo=UTC),
            datetime(2027, 2, 1, tzinfo=UTC),
            "2027-01",
        ),
        # December rolls over into the next year.
        (
            _ms(2026, 12, 31, 23, 59, 59),
            datetime(2026, 12, 1, tzinfo=UTC),
            datetime(2027, 1, 1, tzinfo=UTC),
            "2026-12",
        ),
        # A leap-year February ends on the 29th.
        (
            _ms(2028, 2, 29, 12),
            datetime(2028, 2, 1, tzinfo=UTC),
            datetime(2028, 3, 1, tzinfo=UTC),
            "2028-02",
        ),
    ],
)
def test_the_month_containing_an_instant(
    now_ms: int, start: datetime, end: datetime, key: str
) -> None:
    month = Month.containing(now_ms)

    assert (month.start, month.end, month.key) == (start, end, key)


def test_months_are_utc_whatever_the_local_time_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    # 2027-01-31T23:30Z is already February in Madrid (UTC+1): the quota month is still January.
    monkeypatch.setenv("TZ", "Europe/Madrid")

    assert Month.containing(_ms(2027, 1, 31, 23, 30)).key == "2027-01"
