"""Error responses as RFC 9457 Problem Details, plus `code` and `request_id` (ADR 0013).

Every error the API returns has the same shape and media type (`application/problem+json`).
The catalogue of codes is documented in docs/features/errors.md (enforced by a contract test).
"""

from collections.abc import Mapping
from enum import StrEnum
from http import HTTPStatus
from typing import Any, ClassVar, cast

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from lexis.api.request_id import REQUEST_ID_HEADER, get_request_id

PROBLEM_JSON = "application/problem+json"
_DOCS_URL = "https://github.com/Lobosanplay/lexis/blob/main/docs/features/errors.md"
_VALIDATION_ERROR_DETAIL = "The request is invalid. See `errors` for each problem."
_INTERNAL_ERROR_DETAIL = "An unexpected error occurred. Quote the request_id when reporting it."


class ErrorCode(StrEnum):
    """Stable, machine-readable error codes. Clients branch on these, never on messages."""

    BAD_REQUEST = "BAD_REQUEST"
    UNAUTHORIZED = "UNAUTHORIZED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    RATE_LIMITED = "RATE_LIMITED"
    QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
    HTTP_ERROR = "HTTP_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# HTTP errors raised by the framework or `HTTPException`, mapped to codes. Others: HTTP_ERROR.
_STATUS_CODES: dict[int, ErrorCode] = {
    status.HTTP_400_BAD_REQUEST: ErrorCode.BAD_REQUEST,
    status.HTTP_404_NOT_FOUND: ErrorCode.NOT_FOUND,
    status.HTTP_405_METHOD_NOT_ALLOWED: ErrorCode.METHOD_NOT_ALLOWED,
    status.HTTP_413_CONTENT_TOO_LARGE: ErrorCode.PAYLOAD_TOO_LARGE,
}


class FieldError(BaseModel):
    loc: list[str | int] = Field(description="Where the problem is, e.g. ['body', 'texts', 0]")
    msg: str
    type: str


class ProblemDetails(BaseModel):
    """RFC 9457 Problem Details with Lexis extension members `code`, `request_id`, `errors`."""

    type: str = Field(description="URI documenting this error code")
    title: str = Field(description="Short, human-readable summary of the error type")
    status: int = Field(description="HTTP status code")
    detail: str = Field(description="Human-readable explanation of this occurrence")
    code: ErrorCode = Field(description="Stable machine-readable code")
    request_id: str = Field(description="Also in the X-Request-ID header; quote it in bug reports")
    errors: list[FieldError] | None = Field(
        default=None, description="Field-level problems (validation errors only)"
    )


class LexisError(Exception):
    """Base for domain errors. Subclasses set `status_code`, `code` and `title`."""

    status_code: ClassVar[int] = status.HTTP_400_BAD_REQUEST
    code: ClassVar[ErrorCode] = ErrorCode.BAD_REQUEST
    title: ClassVar[str] = "Bad Request"
    headers: ClassVar[Mapping[str, str]] = {}  # e.g. WWW-Authenticate on 401

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail

    def response_headers(self) -> Mapping[str, str]:
        """Headers for this occurrence; the class's fixed `headers` unless overridden."""
        return self.headers


# One message for every authentication failure, so clients can't tell a revoked key from an
# unknown one (ADR 0021). The reason is logged server-side instead.
UNAUTHORIZED_DETAIL = "A valid API key is required: send `Authorization: Bearer lx_...`."
ADMIN_UNAUTHORIZED_DETAIL = "The admin token is required: send `Authorization: Bearer <token>`."


class UnauthorizedError(LexisError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = ErrorCode.UNAUTHORIZED
    title = "Unauthorized"
    # RFC 9110: a 401 must say which scheme to use.
    headers: ClassVar[Mapping[str, str]] = {"WWW-Authenticate": "Bearer"}

    def __init__(self, detail: str = UNAUTHORIZED_DETAIL) -> None:
        super().__init__(detail)


class RateLimitedError(LexisError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = ErrorCode.RATE_LIMITED
    title = "Too Many Requests"

    def __init__(self, detail: str, headers: Mapping[str, str]) -> None:
        super().__init__(detail)
        self._headers = headers  # Retry-After and RateLimit: they differ per occurrence

    def response_headers(self) -> Mapping[str, str]:
        return self._headers


class QuotaExceededError(LexisError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = ErrorCode.QUOTA_EXCEEDED
    title = "Too Many Requests"

    def __init__(self, detail: str, retry_after_s: int) -> None:
        super().__init__(detail)
        self.retry_after_s = retry_after_s  # until the month ends

    def response_headers(self) -> Mapping[str, str]:
        return {"Retry-After": str(self.retry_after_s)}


class NotFoundError(LexisError):
    status_code = status.HTTP_404_NOT_FOUND
    code = ErrorCode.NOT_FOUND
    title = "Not Found"


def _type_uri(code: ErrorCode) -> str:
    return f"{_DOCS_URL}#{code.value.lower()}"


def problem_response(
    request: Request,
    *,
    status_code: int,
    code: ErrorCode,
    detail: str,
    title: str | None = None,
    errors: list[FieldError] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = get_request_id(request)
    problem = ProblemDetails(
        type=_type_uri(code),
        title=title or HTTPStatus(status_code).phrase,
        status=status_code,
        detail=detail,
        code=code,
        request_id=request_id,
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(mode="json", exclude_none=True),
        status_code=status_code,
        media_type=PROBLEM_JSON,
        # The 500 handler runs outside the request-ID middleware, so the header is set here too.
        headers={**(headers or {}), REQUEST_ID_HEADER: request_id},
    )


# Starlette's handler signature is (Request, Exception); it only calls each handler for the
# exception type it was registered with, so the casts below are safe.
async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    exc = cast(RequestValidationError, exc)
    # Keep where/what/type only. Pydantic's error dicts also carry `input` (the submitted value)
    # and `ctx`; echoing user input back can leak large or sensitive text.
    errors = [
        FieldError(loc=list(error["loc"]), msg=str(error["msg"]), type=str(error["type"]))
        for error in exc.errors()
    ]
    return problem_response(
        request,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        code=ErrorCode.VALIDATION_ERROR,
        detail=_VALIDATION_ERROR_DETAIL,
        errors=errors,
    )


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    exc = cast(StarletteHTTPException, exc)
    return problem_response(
        request,
        status_code=exc.status_code,
        code=_STATUS_CODES.get(exc.status_code, ErrorCode.HTTP_ERROR),
        detail=str(exc.detail),
        headers=dict(exc.headers or {}),  # e.g. `Allow` on 405
    )


async def _lexis_error(request: Request, exc: Exception) -> JSONResponse:
    exc = cast(LexisError, exc)
    return problem_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        title=exc.title,
        detail=exc.detail,
        headers=dict(exc.response_headers()),
    )


async def _unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    # Never include `exc` in the response. Starlette re-raises it after this response is sent,
    # so the server logs the full traceback.
    return problem_response(
        request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code=ErrorCode.INTERNAL_ERROR,
        detail=_INTERNAL_ERROR_DETAIL,
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(LexisError, _lexis_error)
    app.add_exception_handler(Exception, _unhandled_error)


_EXAMPLE_REQUEST_ID = "3f9c2a7e5b1d4c8e9a0b6d2f4e8c1a7b"


def _problem_example(
    status_code: int, code: ErrorCode, detail: str, errors: list[FieldError] | None = None
) -> dict[str, Any]:
    # Built with the real model, so an example can't drift from the schema (ADR 0016).
    problem = ProblemDetails(
        type=_type_uri(code),
        title=HTTPStatus(status_code).phrase,
        status=status_code,
        detail=detail,
        code=code,
        request_id=_EXAMPLE_REQUEST_ID,
        errors=errors,
    )
    return problem.model_dump(mode="json", exclude_none=True)


def _problem_response_doc(
    description: str, summary: str, example: dict[str, Any]
) -> dict[str, Any]:
    # `model` registers ProblemDetails in components; `content` sets the real media type.
    return {
        "description": description,
        "model": ProblemDetails,
        "content": {
            PROBLEM_JSON: {
                "schema": {"$ref": "#/components/schemas/ProblemDetails"},
                "examples": {example["code"].lower(): {"summary": summary, "value": example}},
            }
        },
    }


# Every route can fail unexpectedly.
APP_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_500_INTERNAL_SERVER_ERROR: _problem_response_doc(
        "Unexpected error. No internals are returned; quote the request_id.",
        "Unhandled server error",
        _problem_example(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            ErrorCode.INTERNAL_ERROR,
            _INTERNAL_ERROR_DETAIL,
        ),
    ),
}
# Only routers whose routes accept input (M4: /v1/classify). The 422 entry also stops FastAPI adding
# its own default `HTTPValidationError` schema. 413: the body size limit (ADR 0015).
INPUT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_413_CONTENT_TOO_LARGE: _problem_response_doc(
        "Request body larger than LEXIS_MAX_BODY_BYTES",
        "Body over the size limit",
        _problem_example(
            status.HTTP_413_CONTENT_TOO_LARGE,
            ErrorCode.PAYLOAD_TOO_LARGE,
            "The request body exceeds the limit of 2097152 bytes.",
        ),
    ),
    status.HTTP_422_UNPROCESSABLE_CONTENT: _problem_response_doc(
        "Validation error; `errors` lists each problem's location",
        "A text over the character limit",
        _problem_example(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            _VALIDATION_ERROR_DETAIL,
            [
                FieldError(
                    loc=["body", "texts", 1],
                    msg="String should have at most 10000 characters",
                    type="string_too_long",
                )
            ],
        ),
    ),
}

_NOT_FOUND_KEY_DETAIL = "No API key with this id."


# Admin routes that address one key by id (ADR 0022).
KEY_NOT_FOUND_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: _problem_response_doc(
        "No key with this id",
        "Unknown key id",
        _problem_example(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, _NOT_FOUND_KEY_DETAIL),
    ),
}

# Routers that require the admin token (/admin, ADR 0022).
ADMIN_AUTH_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: _problem_response_doc(
        "Missing or wrong admin token (all answered alike)",
        "No valid admin token",
        _problem_example(
            status.HTTP_401_UNAUTHORIZED, ErrorCode.UNAUTHORIZED, ADMIN_UNAUTHORIZED_DETAIL
        ),
    ),
}


def key_not_found() -> NotFoundError:
    return NotFoundError(_NOT_FOUND_KEY_DETAIL)


# Routers that require an API key (/v1, ADR 0021).
AUTH_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_401_UNAUTHORIZED: _problem_response_doc(
        "Missing, malformed, unknown or revoked API key (all answered alike)",
        "No valid API key",
        _problem_example(status.HTTP_401_UNAUTHORIZED, ErrorCode.UNAUTHORIZED, UNAUTHORIZED_DETAIL),
    ),
}


def _header_doc(description: str, example: str | int) -> dict[str, Any]:
    schema = {"type": "integer"} if isinstance(example, int) else {"type": "string"}
    return {"description": description, "schema": schema, "example": example}


# Headers on every rate-limited response, success or 429 (ADR 0023).
RATE_LIMIT_HEADERS: dict[str, dict[str, Any]] = {
    "RateLimit-Policy": _header_doc(
        "The quota policy: `q` requests per `w` seconds (draft-ietf-httpapi-ratelimit-headers)",
        '"default";q=60;w=60',
    ),
    "RateLimit": _header_doc(
        "Now: `a` requests available; `w` the window, or on a 429 the seconds to wait",
        '"default";a=0;w=12',
    ),
}

_RATE_LIMITED_EXAMPLE_DETAIL = "Rate limit exceeded: 60 requests per 60 s. Retry after 12 s."

# Routers whose requests count against a key's rate limit (/v1, ADR 0023).
RATE_LIMIT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_429_TOO_MANY_REQUESTS: {
        **_problem_response_doc(
            "Over the key's rate limit; retry after `Retry-After` seconds",
            "Rate limit exceeded",
            _problem_example(
                status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorCode.RATE_LIMITED,
                _RATE_LIMITED_EXAMPLE_DETAIL,
            ),
        ),
        "headers": {
            "Retry-After": _header_doc("Seconds to wait before retrying (at least 1)", 12),
            **RATE_LIMIT_HEADERS,
        },
    },
}


# Routes that process texts (M4: /v1/classify/...) charge the monthly quota (ADR 0024).
QUOTA_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_429_TOO_MANY_REQUESTS: {
        **_problem_response_doc(
            "Over the key's monthly quota of texts (`QUOTA_EXCEEDED`), or over its rate limit "
            "(`RATE_LIMITED`); retry after `Retry-After` seconds",
            "Monthly quota exceeded",
            _problem_example(
                status.HTTP_429_TOO_MANY_REQUESTS,
                ErrorCode.QUOTA_EXCEEDED,
                "Monthly quota exceeded: 9998 of 10000 texts used; this request needs 5. "
                "The quota resets at 2027-02-01T00:00:00Z.",
            ),
        ),
        "headers": {
            "Retry-After": _header_doc("Seconds to wait before retrying (at least 1)", 12),
            **RATE_LIMIT_HEADERS,
        },
    },
}


def problem_aware_openapi(app: FastAPI) -> dict[str, Any]:
    """OpenAPI schema where error responses list only `application/problem+json`.

    FastAPI also documents `model` under `application/json`, which these responses never use.
    """
    if app.openapi_schema is None:
        schema = get_openapi(
            title=app.title,
            version=app.version,
            summary=app.summary,
            description=app.description,
            routes=app.routes,
            # get_openapi only knows what it's given: without these, tags, license and
            # external docs set on the app silently disappear (ADR 0016).
            tags=app.openapi_tags,
            license_info=app.license_info,
            external_docs=app.openapi_external_docs,
        )
        for path in schema.get("paths", {}).values():
            for operation in path.values():
                for response in operation.get("responses", {}).values():
                    content = response.get("content", {})
                    if PROBLEM_JSON in content:
                        content.pop("application/json", None)
        app.openapi_schema = schema
    return app.openapi_schema
