"""Liveness and readiness probes (issue #22, ADR 0010)."""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

import lexis
from lexis.core.checks import PostgresCheck, RedisCheck
from lexis.core.readiness import ReadinessCheck
from lexis.core.settings import Settings
from lexis.main import create_app

LEAKY_DSN = "postgresql://lexis:super-secret-password@db.internal:5432/lexis"


@dataclass
class FakeCheck:
    name: str
    delay_s: float = 0.0
    error: Exception | None = None

    async def check(self) -> None:
        await asyncio.sleep(self.delay_s)
        if self.error is not None:
            raise self.error


def _settings(ready_timeout_s: float = 2.0) -> Settings:
    return Settings(
        postgres_password=SecretStr("pw"),
        redis_password=SecretStr("pw"),
        ready_timeout_s=ready_timeout_s,
    )


async def _call(
    path: str, checks: Sequence[ReadinessCheck], timeout_s: float = 2.0
) -> tuple[int, dict[str, Any]]:  # JSON bodies are untyped
    app = create_app(_settings(timeout_s), readiness_checks=checks)
    async with (
        LifespanManager(app) as manager,
        AsyncClient(transport=ASGITransport(app=manager.app), base_url="http://test") as http,
    ):
        response = await http.get(path)
        return response.status_code, response.json()


# --- /health (liveness) --------------------------------------------------------------


async def test_health_reports_ok_version_and_uptime() -> None:
    status, body = await _call("/health", [])

    assert status == 200
    assert body["status"] == "ok"
    assert body["version"] == lexis.__version__
    assert isinstance(body["uptime_s"], float)
    assert body["uptime_s"] >= 0


async def test_health_stays_ok_when_every_dependency_is_down() -> None:
    status, body = await _call("/health", [FakeCheck("postgres", error=ConnectionError())])

    assert (status, body["status"]) == (200, "ok")


# --- /ready (readiness) --------------------------------------------------------------


async def test_ready_is_200_when_all_checks_pass() -> None:
    status, body = await _call("/ready", [FakeCheck("postgres"), FakeCheck("redis")])

    assert status == 200
    assert body["status"] == "ready"
    assert set(body["checks"]) == {"postgres", "redis"}
    assert body["checks"]["postgres"]["status"] == "ok"


async def test_ready_is_503_when_any_check_fails() -> None:
    status, body = await _call(
        "/ready", [FakeCheck("postgres"), FakeCheck("redis", error=ConnectionError())]
    )

    assert status == 503
    assert body["status"] == "not_ready"
    assert body["checks"] == {
        "postgres": {"status": "ok", "latency_ms": pytest.approx(0, abs=50), "error": None},
        "redis": {
            "status": "error",
            "latency_ms": pytest.approx(0, abs=50),
            "error": "ConnectionError",
        },
    }


async def test_a_slow_check_times_out_without_delaying_the_others() -> None:
    started = time.monotonic()

    status, body = await _call(
        "/ready", [FakeCheck("fast"), FakeCheck("slow", delay_s=30)], timeout_s=0.2
    )

    assert time.monotonic() - started < 5
    assert status == 503
    assert body["checks"]["fast"]["status"] == "ok"
    assert body["checks"]["slow"]["error"] == "TimeoutError"


async def test_checks_run_concurrently() -> None:
    started = time.monotonic()

    await _call("/ready", [FakeCheck(f"c{i}", delay_s=0.3) for i in range(5)])

    assert time.monotonic() - started < 1.2  # sequential would take at least 1.5 s


async def test_failure_details_never_leak_into_the_response() -> None:
    status, body = await _call("/ready", [FakeCheck("postgres", error=OSError(LEAKY_DSN))])

    assert status == 503
    assert "super-secret-password" not in str(body)
    assert "db.internal" not in str(body)


# --- real checks against a closed port (no server needed) ----------------------------


@pytest.mark.parametrize(
    "check",
    [
        PostgresCheck(SecretStr("postgresql://u:p@127.0.0.1:1/db")),
        RedisCheck(SecretStr("redis://:p@127.0.0.1:1/0")),
    ],
    ids=["postgres", "redis"],
)
async def test_real_checks_fail_fast_on_an_unreachable_server(check: ReadinessCheck) -> None:
    status, body = await _call("/ready", [check])

    assert status == 503
    error = body["checks"][check.name]["error"]
    assert error in {"ConnectionRefusedError", "ConnectionError", "OSError"}


# --- Postgres connection cleanup -----------------------------------------------------


class FakeConnection:
    def __init__(self, error: BaseException | None) -> None:
        self.error = error
        self.closed = False
        self.terminated = False

    async def fetchval(self, query: str) -> int:
        if self.error is not None:
            raise self.error
        return 1

    async def close(self) -> None:
        self.closed = True

    def terminate(self) -> None:
        self.terminated = True


@pytest.mark.parametrize(
    ("error", "closed", "terminated"),
    [
        (None, True, False),  # success: graceful close
        (OSError("query failed"), False, True),  # failure: drop the socket
        (asyncio.CancelledError(), False, True),  # timeout/cancellation: drop the socket
    ],
    ids=["success", "query-error", "cancelled"],
)
async def test_postgres_check_always_releases_its_connection(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException | None,
    closed: bool,
    terminated: bool,
) -> None:
    connection = FakeConnection(error)

    async def fake_connect(dsn: str) -> FakeConnection:
        return connection

    monkeypatch.setattr("lexis.core.checks.asyncpg.connect", fake_connect)
    check = PostgresCheck(SecretStr("postgresql://u:p@host:5432/db"))

    if error is None:
        await check.check()
    else:
        with pytest.raises(type(error)):
            await check.check()

    assert (connection.closed, connection.terminated) == (closed, terminated)
