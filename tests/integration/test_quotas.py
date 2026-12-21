"""Monthly quotas and usage recording through the app (issue #43, ADR 0024).

No real endpoint processes texts until M4, so a test-only route charges them the way M4's
endpoints will: `async with quota.charge(texts=n): ...`.
"""

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from db_test_model import NoteRepository
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient, Response
from pydantic import BaseModel, SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import FakeClock, log_lines
from lexis.api.errors import QUOTA_ERROR_RESPONSES
from lexis.auth.dependencies import get_principal
from lexis.auth.models import ApiKey, UsageEvent
from lexis.core.settings import Settings
from lexis.db.session import SessionDep
from lexis.quota.months import Month
from lexis.quota.service import QuotaDep
from lexis.quota.store import QuotaStore
from lexis.ratelimit.limiter import connect_redis

LIMIT = 10
ROUTE = "/v1/_test/process/{task}"
NOW = datetime(2027, 1, 15, 8, tzinfo=UTC)  # the fake clock's start
RESETS_AT = "2027-02-01T00:00:00Z"


class _Texts(BaseModel):
    texts: list[str]
    fail_with: int | None = None
    note: str | None = None  # a row the endpoint writes before it (maybe) fails


@pytest.fixture
def app(db_app: FastAPI, quota_store: QuotaStore) -> FastAPI:
    settings: Settings = db_app.state.settings
    db_app.state.settings = settings.model_copy(
        update={"quota_texts_per_month": LIMIT, "rate_limit_requests": 1000}
    )
    db_app.state.quota_store = quota_store  # fake clock, a key prefix of its own

    router = APIRouter(dependencies=[Depends(get_principal)], responses=QUOTA_ERROR_RESPONSES)

    @router.post(ROUTE)
    async def process(
        task: str, body: _Texts, quota: QuotaDep, session: SessionDep
    ) -> dict[str, Any]:
        async with quota.charge(texts=len(body.texts)):
            if body.note:
                await NoteRepository(session).add(body.note)
            if body.fail_with == 500:
                raise RuntimeError("the model crashed")
            if body.fail_with:
                raise HTTPException(body.fail_with)
        return {"task": task, "processed": len(body.texts)}

    db_app.include_router(router)
    return db_app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    # raise_app_exceptions=False: a crashing endpoint becomes the client-visible 500.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


@pytest.fixture
def admin(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.admin_token_secret().get_secret_value()}"}


@pytest.fixture
async def key(client: AsyncClient, admin: dict[str, str]) -> dict[str, str]:
    return await _issue(client, admin)


async def _issue(client: AsyncClient, admin: dict[str, str], **fields: Any) -> dict[str, str]:
    created = await client.post("/admin/keys", json={"name": "quota", **fields}, headers=admin)
    assert created.status_code == 201
    return {"Authorization": f"Bearer {created.json()['key']}"}


def _public_id(key: dict[str, str]) -> str:
    return key["Authorization"].split("_")[1]


async def _process(
    client: AsyncClient,
    key: dict[str, str],
    n: int,
    fail_with: int | None = None,
    note: str | None = None,
) -> Response:
    body = {"texts": ["hola"] * n, "fail_with": fail_with, "note": note}
    return await client.post("/v1/_test/process/sentiment", json=body, headers=key)


async def _quota(client: AsyncClient, key: dict[str, str]) -> dict[str, Any]:
    me = await client.get("/v1/me", headers=key)
    assert me.status_code == 200
    quota: dict[str, Any] = me.json()["quota"]
    return quota


# --- the limit -----------------------------------------------------------------------------


async def test_texts_up_to_the_quota_are_processed_and_more_are_not(
    client: AsyncClient, key: dict[str, str]
) -> None:
    assert (await _process(client, key, 9)).status_code == 200  # just below
    assert (await _process(client, key, 1)).status_code == 200  # exactly at the limit
    assert (await _process(client, key, 1)).status_code == 429  # above


async def test_a_batch_larger_than_what_is_left_is_rejected_whole(
    client: AsyncClient, key: dict[str, str]
) -> None:
    await _process(client, key, 8)

    assert (await _process(client, key, 3)).status_code == 429
    assert (await _quota(client, key))["used"] == 8  # nothing of the rejected batch counted
    assert (await _process(client, key, 2)).status_code == 200


async def test_over_quota_is_429_with_the_reset_time(
    client: AsyncClient, key: dict[str, str]
) -> None:
    await _process(client, key, LIMIT)

    rejected = await _process(client, key, 1)

    assert rejected.status_code == 429
    assert rejected.headers["content-type"] == "application/problem+json"
    body = rejected.json()
    assert (body["code"], body["title"]) == ("QUOTA_EXCEEDED", "Too Many Requests")
    assert RESETS_AT in body["detail"]
    # Seconds from 2027-01-15T08:00Z to 2027-02-01T00:00Z.
    assert rejected.headers["retry-after"] == str((16 * 24 + 16) * 3600)


async def test_each_key_has_its_own_quota(
    client: AsyncClient, admin: dict[str, str], key: dict[str, str]
) -> None:
    other = await _issue(client, admin)
    await _process(client, key, LIMIT)

    assert (await _process(client, other, 1)).status_code == 200


async def test_a_key_can_have_its_own_monthly_quota(
    client: AsyncClient, admin: dict[str, str]
) -> None:
    small = await _issue(client, admin, monthly_quota=2)

    assert (await _process(client, small, 2)).status_code == 200
    assert (await _process(client, small, 1)).status_code == 429
    assert (await _quota(client, small))["limit"] == 2


# --- the month -----------------------------------------------------------------------------


async def test_the_quota_resets_at_the_start_of_the_utc_month(
    client: AsyncClient, key: dict[str, str], clock: FakeClock
) -> None:
    clock.now_ms = int(datetime(2027, 2, 1, tzinfo=UTC).timestamp() * 1000) - 1  # Jan 31, last ms
    await _process(client, key, LIMIT)

    last_ms = await _process(client, key, 1)
    assert last_ms.status_code == 429
    assert last_ms.headers["retry-after"] == "1"  # 1 ms, rounded up

    clock.advance(0.001)  # 2027-02-01T00:00:00.000Z
    assert (await _process(client, key, 1)).status_code == 200
    assert await _quota(client, key) == {
        "limit": LIMIT,
        "used": 1,
        "remaining": LIMIT - 1,
        "resets_at": "2027-03-01T00:00:00Z",
    }


# --- /v1/me --------------------------------------------------------------------------------


async def test_me_shows_the_quota_without_charging_it(
    client: AsyncClient, key: dict[str, str]
) -> None:
    await _process(client, key, 3)

    first, second = await _quota(client, key), await _quota(client, key)

    assert first == second == {"limit": LIMIT, "used": 3, "remaining": 7, "resets_at": RESETS_AT}


async def test_remaining_is_never_negative(
    app: FastAPI, client: AsyncClient, key: dict[str, str]
) -> None:
    await _process(client, key, 5)
    settings: Settings = app.state.settings
    app.state.settings = settings.model_copy(update={"quota_texts_per_month": 3})  # lowered

    assert await _quota(client, key) == {
        "limit": 3,
        "used": 5,
        "remaining": 0,
        "resets_at": RESETS_AT,
    }


# --- usage events: the source of truth ------------------------------------------------------


async def _events(session: AsyncSession, key: dict[str, str]) -> list[UsageEvent]:
    statement = (
        select(UsageEvent)
        .join(ApiKey, ApiKey.id == UsageEvent.api_key_id)
        .where(ApiKey.public_id == _public_id(key))
        .order_by(UsageEvent.id)
    )
    return list(await session.scalars(statement))


async def test_each_processed_request_is_recorded(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession
) -> None:
    response = await _process(client, key, 3)

    [event] = await _events(db_session, key)
    assert (event.route, event.texts, event.status) == (ROUTE, 3, 200)  # the template, not the path
    assert event.request_id == response.headers["x-request-id"]
    assert event.occurred_at == NOW  # the clock that chose the month, not the database's


@pytest.mark.parametrize("failure", [500, 503, 422])
async def test_a_failed_request_is_recorded_but_not_charged(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession, failure: int
) -> None:
    response = await _process(client, key, 4, fail_with=failure)

    assert response.status_code == failure
    assert (await _quota(client, key))["used"] == 0  # given back
    [event] = await _events(db_session, key)
    assert (event.texts, event.status) == (4, failure)


async def test_the_record_is_committed_with_the_endpoints_work(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession
) -> None:
    await _process(client, key, 2, note="kept")

    # A rollback discards anything flushed but not committed (the commit only released a
    # savepoint inside the test transaction, which survives this rollback).
    await db_session.rollback()
    assert [e.texts for e in await _events(db_session, key)] == [2]
    assert await NoteRepository(db_session).count() == 1


async def test_a_failed_endpoints_own_writes_are_discarded(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession
) -> None:
    # The usage record is committed even on failure; the endpoint's half-done work must not
    # ride along with it.
    await _process(client, key, 2, fail_with=500, note="half-done")

    await db_session.rollback()
    assert await NoteRepository(db_session).count() == 0
    assert [e.status for e in await _events(db_session, key)] == [500]


async def test_rejected_requests_are_not_recorded(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession
) -> None:
    await _process(client, key, LIMIT)
    await _process(client, key, 1)  # 429: nothing was processed

    assert [e.status for e in await _events(db_session, key)] == [200]


async def test_a_lost_counter_is_rebuilt_from_the_recorded_usage(
    client: AsyncClient,
    key: dict[str, str],
    redis_client: Redis,
    rate_limit_prefix: str,
    log_stream: io.StringIO,
) -> None:
    await _process(client, key, 6)
    await _process(client, key, 2, fail_with=500)  # recorded, not counted
    # Redis restarted without persistence, flushed, or the key evicted:
    await redis_client.delete(f"{rate_limit_prefix}:{{{_public_id(key)}}}:2027-01")

    assert (await _quota(client, key))["used"] == 6  # successes only
    assert (await _process(client, key, 5)).status_code == 429  # 6 + 5 > 10
    seeded = [e for e in log_lines(log_stream) if e["event"] == "quota_counter_seeded"]
    # At the month's first request (0), then once after the loss; afterwards Redis has it.
    assert [e["used"] for e in seeded] == [0, 6]


async def test_usage_from_another_month_is_not_counted(
    client: AsyncClient,
    key: dict[str, str],
    clock: FakeClock,
    redis_client: Redis,
    rate_limit_prefix: str,
) -> None:
    clock.now_ms = int(datetime(2026, 12, 31, 23, 59, tzinfo=UTC).timestamp() * 1000)
    await _process(client, key, 7)  # December
    clock.now_ms = int(NOW.timestamp() * 1000)
    await _process(client, key, 2)  # January
    await redis_client.delete(f"{rate_limit_prefix}:{{{_public_id(key)}}}:2027-01")

    assert (await _quota(client, key))["used"] == 2


# --- Redis unavailable ------------------------------------------------------------------------


async def test_with_redis_down_postgres_decides(
    app: FastAPI,
    client: AsyncClient,
    key: dict[str, str],
    db_session: AsyncSession,
    clock: FakeClock,
    log_stream: io.StringIO,
) -> None:
    await _process(client, key, 8)  # counted in Redis and recorded
    unreachable = connect_redis(SecretStr("redis://127.0.0.1:1/0"), timeout_s=0.25)
    app.state.quota_store = QuotaStore(unreachable, clock=clock, prefix="unused")

    assert (await _process(client, key, 2)).status_code == 200  # 8 + 2 = 10, from Postgres
    assert (await _process(client, key, 1)).status_code == 429  # 10 recorded
    assert await _quota(client, key) == {
        "limit": LIMIT,
        "used": 10,
        "remaining": 0,
        "resets_at": RESETS_AT,
    }
    assert [e.texts for e in await _events(db_session, key)] == [8, 2]
    events = [e["event"] for e in log_lines(log_stream)]
    assert "quota_counter_unavailable" in events
    await unreachable.aclose()


async def test_charging_no_texts_is_a_programming_error(
    client: AsyncClient, key: dict[str, str], db_session: AsyncSession
) -> None:
    # M4's request validation requires at least one text; reaching charge(0) is a bug.
    assert (await _process(client, key, 0)).status_code == 500
    assert await _events(db_session, key) == []


async def test_with_redis_down_a_failure_has_nothing_to_give_back(
    app: FastAPI,
    client: AsyncClient,
    key: dict[str, str],
    db_session: AsyncSession,
    clock: FakeClock,
) -> None:
    unreachable = connect_redis(SecretStr("redis://127.0.0.1:1/0"), timeout_s=0.25)
    app.state.quota_store = QuotaStore(unreachable, clock=clock, prefix="unused")

    assert (await _process(client, key, 3, fail_with=500)).status_code == 500

    assert [(e.texts, e.status) for e in await _events(db_session, key)] == [(3, 500)]
    assert (await _quota(client, key))["used"] == 0
    await unreachable.aclose()


class _RefundFails(QuotaStore):
    """Redis answered the reservation, then went away before the refund."""

    async def refund(self, subject: str, month: Month, *, texts: int) -> None:
        raise RedisConnectionError("Redis went away")


async def test_a_failed_refund_is_logged_and_the_request_still_answers(
    app: FastAPI,
    client: AsyncClient,
    key: dict[str, str],
    quota_store: QuotaStore,
    log_stream: io.StringIO,
) -> None:
    app.state.quota_store = _RefundFails(
        quota_store.redis, clock=quota_store.clock, prefix=quota_store.prefix
    )

    assert (await _process(client, key, 4, fail_with=500)).status_code == 500

    [event] = [e for e in log_lines(log_stream) if e["event"] == "quota_refund_failed"]
    assert (event["texts"], event["level"]) == (4, "warning")
    # Known cost (ADR 0024): the counter stays 4 too high until it's rebuilt from Postgres.
    assert (await _quota(client, key))["used"] == 4


# --- logs ------------------------------------------------------------------------------------


async def test_quota_rejections_are_logged_with_the_key_id(
    client: AsyncClient, key: dict[str, str], log_stream: io.StringIO
) -> None:
    await _process(client, key, LIMIT)
    await _process(client, key, 3)

    [event] = [e for e in log_lines(log_stream) if e["event"] == "quota_exceeded"]
    assert event["api_key_id"] == _public_id(key)
    assert (event["used"], event["limit"], event["texts"]) == (LIMIT, LIMIT, 3)
