"""Structured logging: JSON pipeline, access log, context, privacy (issue #24, ADR 0014)."""

import asyncio
import io
import json
import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
import structlog
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, SecretStr

from lexis.core.logging import configure_logging, drop_duplicate_asgi_tracebacks
from lexis.core.settings import Settings
from lexis.main import create_app

SECRETS = ("body-secret-123", "query-secret-456", "Bearer header-secret-789")


class Payload(BaseModel):
    text: str


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    yield stream
    logging.getLogger().handlers.clear()  # don't leak the test stream into other tests


def _settings(**overrides: Any) -> Settings:  # pydantic validates the values
    return Settings(
        postgres_password=SecretStr("x"),
        redis_password=SecretStr("x"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
        **overrides,
    )


def _lines(stream: io.StringIO) -> list[dict[str, Any]]:  # JSON log lines are untyped
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def _app(stream: io.StringIO, **overrides: Any) -> FastAPI:
    settings = _settings(log_format="json", **overrides)
    app = create_app(settings, readiness_checks=[])
    configure_logging(settings, stream=stream)  # same pipeline, captured

    log = structlog.get_logger("test")

    async def helper() -> None:
        log.info("inside_helper")

    @app.get("/items/{item_id}")
    async def item(item_id: int, delay: float = 0) -> dict[str, int]:
        await asyncio.sleep(delay)
        await helper()
        return {"item_id": item_id}

    @app.post("/echo")
    async def echo(payload: Payload) -> dict[str, int]:
        return {"length": len(payload.text)}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    return app


@pytest.fixture
async def http(log_stream: io.StringIO) -> AsyncIterator[AsyncClient]:
    app = _app(log_stream)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


def _access(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [line for line in lines if line["event"] == "request"]


async def test_access_line_has_the_documented_fields(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    response = await http.get("/items/42")

    [access] = _access(_lines(log_stream))
    assert access["method"] == "GET"
    assert access["route"] == "/items/{item_id}"  # template, not /items/42
    assert access["status"] == 200
    assert isinstance(access["duration_ms"], float)
    assert access["request_id"] == response.headers["x-request-id"]
    assert access["level"] == "info"
    assert "timestamp" in access


async def test_unmatched_routes_are_logged_without_the_raw_path(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    await http.get("/nope/user-data-here")

    [access] = _access(_lines(log_stream))
    assert (access["route"], access["status"]) == ("<unmatched>", 404)
    assert "user-data-here" not in log_stream.getvalue()


async def test_logs_inside_a_request_carry_its_request_id(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    response = await http.get("/items/1")

    [nested] = [line for line in _lines(log_stream) if line["event"] == "inside_helper"]
    assert nested["request_id"] == response.headers["x-request-id"]


async def test_concurrent_requests_never_mix_request_ids(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    # The first request is still sleeping when the second logs: their contexts must stay apart.
    slow, fast = await asyncio.gather(
        http.get("/items/1", params={"delay": 0.2}), http.get("/items/2")
    )

    lines = _lines(log_stream)
    ids = {slow.headers["x-request-id"], fast.headers["x-request-id"]}
    assert len(ids) == 2
    assert {line["request_id"] for line in lines if line["event"] == "inside_helper"} == ids
    assert {line["request_id"] for line in _access(lines)} == ids


async def test_bodies_query_strings_and_auth_headers_are_never_logged(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    await http.post(
        "/echo",
        params={"token": SECRETS[1]},
        json={"text": SECRETS[0]},
        headers={"Authorization": SECRETS[2]},
    )

    output = log_stream.getvalue()
    assert _access(_lines(log_stream))  # something was logged
    for secret in SECRETS:
        assert secret not in output


async def test_a_crash_is_logged_once_with_request_id_and_traceback(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    response = await http.get("/boom")

    lines = _lines(log_stream)
    [crash] = [line for line in lines if line["event"] == "unhandled_exception"]
    assert crash["level"] == "error"
    assert crash["request_id"] == response.headers["x-request-id"]
    assert "RuntimeError: kaboom" in crash["exception"]
    [access] = _access(lines)
    assert access["status"] == 500


async def test_successful_probes_are_debug_and_hidden_at_info(
    http: AsyncClient, log_stream: io.StringIO
) -> None:
    await http.get("/health")

    assert _access(_lines(log_stream)) == []


def test_sensitive_keys_are_redacted(log_stream: io.StringIO) -> None:
    configure_logging(_settings(log_format="json"), stream=log_stream)

    # Fake credentials are the point of this test.
    structlog.get_logger("test").info(
        "oops",
        password="p1",  # noqa: S106
        api_token="t1",  # noqa: S106
        authorization="a1",
        client_secret="s1",  # noqa: S106
        token_count=7,  # suffix matching: an NLP metric, must stay visible
        count=3,
    )

    [line] = _lines(log_stream)
    assert {line[k] for k in ("password", "api_token", "authorization", "client_secret")} == {
        "[REDACTED]"
    }
    assert (line["count"], line["token_count"]) == (3, 7)


def test_stdlib_loggers_go_through_the_same_json_pipeline(log_stream: io.StringIO) -> None:
    configure_logging(_settings(log_format="json"), stream=log_stream)

    logging.getLogger("asyncpg").warning("pool %s exhausted", "main")

    [line] = _lines(log_stream)
    assert (line["event"], line["logger"], line["level"]) == (
        "pool main exhausted",
        "asyncpg",
        "warning",
    )


def test_level_comes_from_settings(log_stream: io.StringIO) -> None:
    configure_logging(_settings(log_format="json", log_level="WARNING"), stream=log_stream)

    structlog.get_logger("test").info("hidden")
    structlog.get_logger("test").warning("shown")

    assert [line["event"] for line in _lines(log_stream)] == ["shown"]


@pytest.mark.parametrize(
    ("env", "log_format", "expect_json"),
    [
        ("development", None, False),
        ("production", None, True),
        ("test", None, True),
        ("development", "json", True),
        ("production", "console", False),
    ],
)
def test_format_selection(
    log_stream: io.StringIO, env: str, log_format: str | None, expect_json: bool
) -> None:
    configure_logging(_settings(env=env, log_format=log_format), stream=log_stream)

    structlog.get_logger("test").info("hello")

    output = log_stream.getvalue().strip()
    assert output.startswith("{") is expect_json
    assert "hello" in output


def test_uvicorns_duplicate_crash_traceback_is_dropped() -> None:
    def record(name: str, msg: str, exc: bool) -> logging.LogRecord:
        info = (RuntimeError, RuntimeError("x"), None) if exc else None
        return logging.LogRecord(name, logging.ERROR, __file__, 1, msg, None, info)

    assert (
        drop_duplicate_asgi_tracebacks(
            record("uvicorn.error", "Exception in ASGI application\n", exc=True)
        )
        is False
    )
    assert (
        drop_duplicate_asgi_tracebacks(record("uvicorn.error", "Something else\n", exc=True))
        is True
    )
    assert (
        drop_duplicate_asgi_tracebacks(record("app", "Exception in ASGI application\n", exc=True))
        is True
    )
