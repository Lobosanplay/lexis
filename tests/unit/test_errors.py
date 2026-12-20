"""Problem Details error responses and request IDs (issue #23, ADR 0013)."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, FastAPI, status
from httpx import ASGITransport, AsyncClient, Response
from pydantic import BaseModel, Field

from lexis.api.errors import VALIDATION_ERROR_RESPONSES, ErrorCode, LexisError

PROBLEM_JSON = "application/problem+json"
LEAKY = "password=hunter2 host=db.internal"


class QuotaExceededError(LexisError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = ErrorCode.HTTP_ERROR
    title = "Quota exceeded"


class Payload(BaseModel):
    text: str = Field(min_length=1)
    count: int


def _add_test_routes(app: FastAPI) -> None:
    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError(LEAKY)

    @app.get("/_quota")
    async def quota() -> None:
        raise QuotaExceededError("Monthly quota of 1000 requests used")

    # Input-accepting routes live on routers with VALIDATION_ERROR_RESPONSES (like /v1).
    router = APIRouter(responses=VALIDATION_ERROR_RESPONSES)

    @router.post("/_echo")
    async def echo(payload: Payload) -> Payload:
        return payload

    app.include_router(router)


@pytest.fixture
async def http(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Like `client`, but app exceptions become 500 responses instead of being re-raised.

    Starlette re-raises unhandled exceptions after sending the 500 (so servers log them);
    httpx's ASGITransport would propagate that into the test by default.
    """
    _add_test_routes(app)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with LifespanManager(app), AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


def _problem(response: Response) -> dict[str, Any]:  # JSON bodies are untyped
    assert response.headers["content-type"] == PROBLEM_JSON
    body: dict[str, Any] = response.json()
    assert body["status"] == response.status_code
    assert body["request_id"] == response.headers["x-request-id"]
    assert body["type"].endswith(f"#{body['code'].lower()}")
    return body


async def test_unknown_route_is_a_404_problem(http: AsyncClient) -> None:
    response = await http.get("/nope")

    assert response.status_code == 404
    body = _problem(response)
    assert (body["code"], body["title"]) == ("NOT_FOUND", "Not Found")


async def test_wrong_method_is_a_405_problem_and_keeps_the_allow_header(http: AsyncClient) -> None:
    response = await http.post("/health")

    assert response.status_code == 405
    assert _problem(response)["code"] == "METHOD_NOT_ALLOWED"
    assert response.headers["allow"] == "GET"


async def test_validation_errors_list_fields_but_never_echo_the_input(http: AsyncClient) -> None:
    response = await http.post("/_echo", json={"text": "", "count": LEAKY})

    assert response.status_code == 422
    body = _problem(response)
    assert body["code"] == "VALIDATION_ERROR"
    assert {tuple(e["loc"]) for e in body["errors"]} == {("body", "text"), ("body", "count")}
    assert set(body["errors"][0]) == {"loc", "msg", "type"}
    assert "hunter2" not in response.text


async def test_unhandled_exception_is_a_generic_500_without_internals(http: AsyncClient) -> None:
    response = await http.get("/_boom")

    assert response.status_code == 500
    body = _problem(response)
    assert body["code"] == "INTERNAL_ERROR"
    for leaked in ("hunter2", "db.internal", "RuntimeError", "Traceback"):
        assert leaked not in response.text


async def test_lexis_errors_use_their_own_status_code_and_detail(http: AsyncClient) -> None:
    response = await http.get("/_quota")

    assert response.status_code == 429
    body = _problem(response)
    assert body["title"] == "Quota exceeded"
    assert body["detail"] == "Monthly quota of 1000 requests used"


async def test_every_response_gets_a_request_id(http: AsyncClient) -> None:
    first = await http.get("/health")
    second = await http.get("/health")

    assert len(first.headers["x-request-id"]) == 32
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


async def test_a_valid_incoming_request_id_is_kept(http: AsyncClient) -> None:
    response = await http.get("/nope", headers={"X-Request-ID": "client-trace-42"})

    assert response.headers["x-request-id"] == "client-trace-42"
    assert _problem(response)["request_id"] == "client-trace-42"


@pytest.mark.parametrize(
    "incoming",
    ["has spaces", "x" * 129, "line\\nbreak", "<script>"],
    ids=["space", "long", "newline", "html"],
)
async def test_an_unsafe_incoming_request_id_is_replaced(http: AsyncClient, incoming: str) -> None:
    response = await http.get("/health", headers={"X-Request-ID": incoming})

    assert response.headers["x-request-id"] != incoming
    assert len(response.headers["x-request-id"]) == 32


async def test_openapi_documents_problem_details_instead_of_fastapis_default(
    http: AsyncClient,
) -> None:
    schema = (await http.get("/openapi.json")).json()

    assert "ProblemDetails" in schema["components"]["schemas"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    responses = schema["paths"]["/_echo"]["post"]["responses"]
    assert list(responses["422"]["content"]) == [PROBLEM_JSON]
    assert list(responses["500"]["content"]) == [PROBLEM_JSON]
    # Routes without input don't claim they can return 422.
    assert "422" not in schema["paths"]["/ready"]["get"]["responses"]


def test_openapi_schema_is_built_once_and_cached(app: FastAPI) -> None:
    assert app.openapi() is app.openapi()
