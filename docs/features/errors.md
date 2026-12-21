# Feature: error responses (Problem Details) and request IDs

- **Milestone / Issue / PR:** M1 / #23 / see devlog 2026-12-20
- **Status:** shipped

## What it does

Every error from the Lexis API has the same shape: an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457)
Problem Details object with media type `application/problem+json`, plus a stable `code` and the
`request_id`. Every response, success or error, carries an `X-Request-ID` header.

## How it works

- `src/lexis/api/request_id.py`: `RequestIDMiddleware` (pure ASGI) accepts a safe incoming
  `X-Request-ID` or generates a UUID4 hex, stores it on `request.state`, and adds it to the response.
- `src/lexis/api/errors.py`: `ErrorCode`, `ProblemDetails`, `LexisError` and four exception handlers
  registered by `create_app`:

| Raised | Handler | Status / code |
| --- | --- | --- |
| `RequestValidationError` (bad body, query or path) | `_validation_error` | 422 `VALIDATION_ERROR` |
| `HTTPException` (incl. unknown route, wrong method) | `_http_error` | its status; code by status |
| `LexisError` subclasses | `_lexis_error` | the subclass's status and code |
| anything else | `_unhandled_error` | 500 `INTERNAL_ERROR` |

- The 500 handler runs in Starlette's outermost `ServerErrorMiddleware`, outside `RequestIDMiddleware`,
  so `problem_response` always sets `X-Request-ID` itself. After sending the 500, Starlette re-raises the
  exception so the server logs the traceback.

## Contract

```http
HTTP/1.1 404 Not Found
content-type: application/problem+json
x-request-id: 3f9c2a7e5b1d4c8e9a0b6d2f4e8c1a7b
```

```json
{
  "type": "https://github.com/Lobosanplay/lexis/blob/main/docs/features/errors.md#not_found",
  "title": "Not Found",
  "status": 404,
  "detail": "Not Found",
  "code": "NOT_FOUND",
  "request_id": "3f9c2a7e5b1d4c8e9a0b6d2f4e8c1a7b"
}
```

Validation errors add `errors`, with **only** `loc`, `msg` and `type` for each problem:

```json
{
  "type": "https://github.com/Lobosanplay/lexis/blob/main/docs/features/errors.md#validation_error",
  "title": "Unprocessable Content",
  "status": 422,
  "detail": "The request is invalid. See `errors` for each problem.",
  "code": "VALIDATION_ERROR",
  "request_id": "…",
  "errors": [
    {"loc": ["body", "text"], "msg": "String should have at least 1 character", "type": "string_too_short"}
  ]
}
```

Clients should branch on `code` (stable) and show `detail` (human text, may change).

## Error code catalogue

Each `type` URI links to one of these headings. New codes are added with the feature that raises them
(a contract test keeps this list and `ErrorCode` identical).

### BAD_REQUEST

400. The request is malformed in a way not covered by validation. Also the default for `LexisError`.

### UNAUTHORIZED

401, with `WWW-Authenticate: Bearer`. Every `/v1` request needs `Authorization: Bearer lx_...`. The
same response is sent whether the key is missing, malformed, unknown, wrong or revoked, so it can't be
used to probe keys. See [authentication](authentication.md).

### VALIDATION_ERROR

422. Body, query or path parameters failed validation. `errors` lists each problem's location.

### NOT_FOUND

404. No route matches the path, or a named resource doesn't exist (e.g. revoking an unknown key id).

### METHOD_NOT_ALLOWED

405. The path exists but not for this HTTP method. The `Allow` header lists valid methods.

### PAYLOAD_TOO_LARGE

413. The request body is larger than `LEXIS_MAX_BODY_BYTES`. Rejected before the body is parsed
(see [input limits](input-limits.md)).

### RATE_LIMITED

429. The API key is over its rate limit. `Retry-After` says how many seconds to wait; the
`RateLimit` and `RateLimit-Policy` headers show the quota (see [rate limiting](rate-limiting.md)).
Requests rejected this way don't count, so waiting `Retry-After` is always enough.

### QUOTA_EXCEEDED

429. The API key has used its monthly quota of texts, or this request's batch doesn't fit in what's
left (batches are all or nothing). `Retry-After` is the number of seconds until the quota resets at
the start of the next UTC month; `detail` gives the reset time. `GET /v1/me` shows the current usage
(see [quotas and usage](quotas-and-usage.md)).

### HTTP_ERROR

Any other HTTP error status without a dedicated code yet. Check `status` and `title`.

### INTERNAL_ERROR

500. An unexpected server error. The response contains no details; quote the `request_id` so the
operator can find the logged traceback.

## Rules and limits

- **Never returned**: exception messages or tracebacks (500), submitted input values (`input`/`ctx`
  from validation errors), internal hostnames.
- **Incoming `X-Request-ID`** is accepted only if it matches `[A-Za-z0-9._-]{1,128}`; otherwise a new ID
  is generated (it will be written to logs in #24, so it can't contain spaces, newlines or markup).
- **Exception**: `GET /ready`'s `503` keeps its probe body (`status` + `checks`), because orchestrators read it
  as is. It still has `X-Request-ID`.
- OpenAPI documents 500 on every route, and 413 and 422 on routers that accept input (`/v1`,
  `INPUT_ERROR_RESPONSES`), all as `application/problem+json` only.

## Configuration

None.

## How to test it

```bash
uv run pytest tests/unit/test_errors.py tests/contract/test_error_catalogue.py
uv run uvicorn --factory lexis.main:create_app &
curl -i http://127.0.0.1:8000/nope
curl -i -X POST http://127.0.0.1:8000/health
curl -i -H 'X-Request-ID: my-trace-1' http://127.0.0.1:8000/nope
```

## Known limitations / future work

- M2 adds `UNAUTHORIZED`, `RATE_LIMITED` and `QUOTA_EXCEEDED`.
- Logging of the request ID and 500 tracebacks through structlog arrives in #24.
