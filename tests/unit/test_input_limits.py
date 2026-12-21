"""Input limits: body size, texts per request, characters per text (issue #25, ADR 0015).

Boundary testing: every limit is exercised just below, at, and just above its value.
Small limits keep the numbers readable; the defaults are checked separately.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr, ValidationError
from starlette.types import Message, Receive, Scope, Send

from lexis.api.body_limit import BodySizeLimitMiddleware
from lexis.api.errors import INPUT_ERROR_RESPONSES
from lexis.api.limits import TextBatchDep
from lexis.api.schemas import TextBatch
from lexis.core.settings import Settings, minimum_body_bytes
from lexis.main import create_app

MAX_CHARS = 10
MAX_TEXTS = 3
MAX_BODY = 70_000  # must cover MAX_TEXTS * MAX_CHARS * 6 + JSON margin (65_536)


def _settings(**overrides: Any) -> Settings:  # pydantic validates the values
    values: dict[str, Any] = {
        "max_text_chars": MAX_CHARS,
        "max_texts_per_request": MAX_TEXTS,
        "max_body_bytes": MAX_BODY,
        **overrides,
    }
    return Settings(
        postgres_password=SecretStr("x"),
        redis_password=SecretStr("x"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
        **values,
    )


def _limited_app() -> FastAPI:
    app = create_app(_settings(), readiness_checks=[])
    # Input-accepting routes live on routers with INPUT_ERROR_RESPONSES (like /v1).
    router = APIRouter(responses=INPUT_ERROR_RESPONSES)

    @router.post("/_batch")
    async def batch(batch: TextBatchDep) -> TextBatch:  # pyright: ignore[reportUnusedFunction]
        return batch

    app.include_router(router)
    return app


@pytest.fixture
async def http() -> AsyncIterator[AsyncClient]:
    app = _limited_app()
    async with (
        LifespanManager(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c,
    ):
        yield c


def _errors(response: Response) -> list[dict[str, Any]]:  # JSON bodies are untyped
    assert response.status_code == 422, response.text
    body: dict[str, Any] = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    errors: list[dict[str, Any]] = body["errors"]
    return errors


# --- characters per text ---------------------------------------------------------------


@pytest.mark.parametrize("length", [MAX_CHARS - 1, MAX_CHARS], ids=["below", "at"])
async def test_texts_up_to_the_character_limit_are_accepted(http: AsyncClient, length: int) -> None:
    response = await http.post("/_batch", json={"texts": ["a" * length]})

    assert response.status_code == 200
    assert response.json() == {"texts": ["a" * length]}


async def test_a_text_over_the_character_limit_is_rejected_with_its_location(
    http: AsyncClient,
) -> None:
    response = await http.post("/_batch", json={"texts": ["ok", "a" * (MAX_CHARS + 1)]})

    [error] = _errors(response)
    assert (error["loc"], error["type"]) == (["body", "texts", 1], "string_too_long")
    assert str(MAX_CHARS) in error["msg"]


async def test_characters_are_counted_not_bytes(http: AsyncClient) -> None:
    # "ñ" is 2 bytes in UTF-8 and "🙂" is 4: the limit is about characters.
    at_limit = "ñ" * (MAX_CHARS - 1) + "🙂"

    assert (await http.post("/_batch", json={"texts": [at_limit]})).status_code == 200
    [error] = _errors(await http.post("/_batch", json={"texts": [at_limit + "ñ"]}))
    assert error["type"] == "string_too_long"


async def test_whitespace_is_trimmed_before_counting(http: AsyncClient) -> None:
    padded = "  " + "a" * MAX_CHARS + "\n\t "

    response = await http.post("/_batch", json={"texts": [padded]})

    assert response.status_code == 200
    assert response.json() == {"texts": ["a" * MAX_CHARS]}


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"], ids=["empty", "spaces", "newline-tab"])
async def test_empty_or_blank_texts_are_rejected(http: AsyncClient, blank: str) -> None:
    [error] = _errors(await http.post("/_batch", json={"texts": ["ok", blank]}))

    assert (error["loc"], error["type"]) == (["body", "texts", 1], "string_too_short")


# --- texts per request -----------------------------------------------------------------


@pytest.mark.parametrize("count", [MAX_TEXTS - 1, MAX_TEXTS], ids=["below", "at"])
async def test_batches_up_to_the_text_limit_are_accepted(http: AsyncClient, count: int) -> None:
    response = await http.post("/_batch", json={"texts": ["a"] * count})

    assert response.status_code == 200


async def test_a_batch_over_the_text_limit_is_rejected(http: AsyncClient) -> None:
    # Every text is also too long: only the batch error is reported (no per-text loop).
    response = await http.post("/_batch", json={"texts": ["a" * (MAX_CHARS + 1)] * (MAX_TEXTS + 1)})

    [error] = _errors(response)
    assert (error["loc"], error["type"]) == (["body", "texts"], "too_long")
    assert str(MAX_TEXTS) in error["msg"]


async def test_an_empty_batch_is_rejected(http: AsyncClient) -> None:
    [error] = _errors(await http.post("/_batch", json={"texts": []}))

    assert (error["loc"], error["type"]) == (["body", "texts"], "too_short")


async def test_unknown_fields_are_rejected(http: AsyncClient) -> None:
    [error] = _errors(await http.post("/_batch", json={"texts": ["a"], "txets": ["typo"]}))

    assert (error["loc"], error["type"]) == (["body", "txets"], "extra_forbidden")


# --- body size -------------------------------------------------------------------------


def _body_of_size(size: int) -> bytes:
    # Valid JSON padded with spaces to exactly `size` bytes.
    body = json.dumps({"texts": ["a"]}).encode()
    return body + b" " * (size - len(body))


def _assert_payload_too_large(response: Response) -> None:
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["code"] == "PAYLOAD_TOO_LARGE"
    assert body["request_id"] == response.headers["x-request-id"]
    assert str(MAX_BODY) in body["detail"]


@pytest.mark.parametrize("size", [MAX_BODY - 1, MAX_BODY], ids=["below", "at"])
async def test_bodies_up_to_the_byte_limit_are_accepted(http: AsyncClient, size: int) -> None:
    response = await http.post(
        "/_batch", content=_body_of_size(size), headers={"content-type": "application/json"}
    )

    assert response.status_code == 200


async def test_a_declared_oversized_body_is_rejected_before_reading(http: AsyncClient) -> None:
    response = await http.post(
        "/_batch", content=_body_of_size(MAX_BODY + 1), headers={"content-type": "application/json"}
    )

    _assert_payload_too_large(response)


async def _chunks(size: int, chunk: int = 8192) -> AsyncIterator[bytes]:
    body = _body_of_size(size)
    for start in range(0, len(body), chunk):
        yield body[start : start + chunk]


@pytest.mark.parametrize(("size", "accepted"), [(MAX_BODY, True), (MAX_BODY + 1, False)])
async def test_streamed_bodies_without_content_length_are_counted(
    http: AsyncClient, size: int, accepted: bool
) -> None:
    # An async generator makes httpx stream the body without a Content-Length header,
    # so only counting the bytes as they arrive can enforce the limit.
    response = await http.post(
        "/_batch", content=_chunks(size), headers={"content-type": "application/json"}
    )

    if accepted:
        assert response.status_code == 200
    else:
        # Not FastAPI's misleading 400 "There was an error parsing the body".
        _assert_payload_too_large(response)


async def _run_middleware(
    headers: list[tuple[bytes, bytes]], messages: list[Message]
) -> list[Message]:
    """Drive BodySizeLimitMiddleware directly; the inner app reads every message."""
    seen: list[Message] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        for _ in messages:
            seen.append(await receive())

    async def receive() -> Message:
        return messages[len(seen)]

    async def send(message: Message) -> None:  # pragma: no cover - inner app never responds
        raise AssertionError(message)

    scope: Scope = {"type": "http", "method": "POST", "path": "/", "headers": headers}
    await BodySizeLimitMiddleware(inner, max_bytes=10)(scope, receive, send)
    return seen


async def test_a_declared_oversized_body_is_never_read() -> None:
    sent: list[Message] = []

    async def inner(scope: Scope, receive: Receive, send: Send) -> None:  # pragma: no cover
        raise AssertionError("the app must not run")

    async def receive() -> Message:  # pragma: no cover - the point: never called
        raise AssertionError("the body must not be read")

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(b"content-length", b"11")],
        "state": {"request_id": "rid-1"},
    }
    await BodySizeLimitMiddleware(inner, max_bytes=10)(scope, receive, send)

    assert sent[0]["status"] == 413


async def test_a_client_disconnect_passes_through_uncounted() -> None:
    messages: list[Message] = [
        {"type": "http.request", "body": b"x" * 10, "more_body": True},
        {"type": "http.disconnect"},
    ]

    assert await _run_middleware([], messages) == messages


async def test_a_malformed_content_length_falls_back_to_counting() -> None:
    messages: list[Message] = [{"type": "http.request", "body": b"x" * 10}]

    assert await _run_middleware([(b"content-length", b"lots")], messages) == messages


# --- settings ----------------------------------------------------------------------------


def test_defaults_are_consistent_and_documented_values() -> None:
    settings = Settings(
        postgres_password=SecretStr("x"),
        redis_password=SecretStr("x"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
    )

    assert (settings.max_text_chars, settings.max_texts_per_request) == (10_000, 32)
    assert settings.max_body_bytes == 2 * 1024 * 1024
    assert settings.max_body_bytes >= minimum_body_bytes(settings)


def test_minimum_body_assumes_six_bytes_per_character_plus_a_margin() -> None:
    # json.dumps escapes "ñ" as ñ by default: 6 bytes for 1 character.
    assert minimum_body_bytes(_settings()) == MAX_TEXTS * MAX_CHARS * 6 + 64 * 1024


def test_a_body_limit_too_small_for_the_largest_valid_batch_fails_at_startup() -> None:
    with pytest.raises(ValidationError, match="LEXIS_MAX_BODY_BYTES"):
        _settings(max_body_bytes=minimum_body_bytes(_settings()) - 1)


def test_a_body_limit_exactly_at_the_minimum_is_accepted() -> None:
    assert _settings(max_body_bytes=minimum_body_bytes(_settings())).max_body_bytes > 0


# --- OpenAPI -----------------------------------------------------------------------------


async def test_openapi_shows_the_configured_limits(http: AsyncClient) -> None:
    schema = (await http.get("/openapi.json")).json()

    texts = schema["components"]["schemas"]["TextBatch"]["properties"]["texts"]
    assert (texts["minItems"], texts["maxItems"]) == (1, MAX_TEXTS)
    assert (texts["items"]["minLength"], texts["items"]["maxLength"]) == (1, MAX_CHARS)
    responses = schema["paths"]["/_batch"]["post"]["responses"]
    assert list(responses["413"]["content"]) == ["application/problem+json"]
