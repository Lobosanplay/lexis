# 0013: Errors as RFC 9457 Problem Details with `code` and `request_id`

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #23

## Context

Before #23, errors had three shapes: FastAPI's `{"detail": ...}`, validation lists that echoed the
submitted input, and a plain-text 500. Clients (the M10 playground, external users) need one
predictable shape, a stable code to branch on, and a way to report a failing request.

## Decision

- **Format**: RFC 9457 Problem Details (`application/problem+json`): `type`, `title`, `status`,
  `detail`, plus extension members `code` (stable `ErrorCode`), `request_id`, and `errors` (validation only).
- `type` is a URI to the code's heading in `docs/features/errors.md`. A contract test keeps
  `ErrorCode` and the documented headings identical.
- **`LexisError`** base exception: domain errors declare `status_code`, `code`, `title`; handlers turn
  them into problems.
- **Validation errors** expose only `loc`, `msg`, `type`; never Pydantic's `input` or `ctx`.
- **500s** expose a generic message only. Starlette re-raises the exception after the response, so the
  server logs the traceback.
- **Request IDs** (moved from #24): pure-ASGI `RequestIDMiddleware`; incoming `X-Request-ID` accepted
  only if it matches `[A-Za-z0-9._-]{1,128}`, otherwise a UUID4 hex. Error responses set the header
  themselves, because the 500 handler runs outside user middleware.
- **OpenAPI**: 500 documented on every route, 422 on routers that accept input (`/v1`), both
  `application/problem+json` only (a small post-processing step removes FastAPI's extra `application/json`).
- `/ready`'s 503 keeps its probe body (an orchestrator contract, not an API error).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Custom envelope `{"error": {...}}` | Works, but unique to us; Problem Details is a standard that tools recognise and still allows our extra fields |
| FastAPI defaults | Inconsistent shapes; validation errors echo input |
| `BaseHTTPMiddleware` for request IDs | Known to buffer responses and break contextvars propagation, which #24 needs |
| Trusting any incoming `X-Request-ID` | Spaces/newlines/markup would end up in headers and logs (log forging) |
| Global `responses=` with 422 | Documents a 422 on routes that take no input (`/ready`) |
| Envelope `type: "about:blank"` | Allowed by the RFC, but a docs link per code is more useful |

## Consequences

- New error conditions add an `ErrorCode` member **and** a heading in `errors.md` (test-enforced).
- Routers with input must use `VALIDATION_ERROR_RESPONSES` so their 422 is documented correctly. (Renamed `INPUT_ERROR_RESPONSES` in #25, when it gained the 413; ADR 0015.)
- Tests of 500s need `ASGITransport(raise_app_exceptions=False)` (Starlette re-raises after responding).
- #24 now covers logging only (structlog, access log, contextvars); its issue was updated.
