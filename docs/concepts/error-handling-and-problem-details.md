# Concept: API error handling, RFC 9457 Problem Details and request IDs

- **First used in:** issue #23 · `src/lexis/api/errors.py`, `src/lexis/api/request_id.py`, ADR 0013

## In one sentence

Errors are part of the API contract: one documented shape, a stable machine-readable code, a
human message, an ID to trace the request, and nothing internal leaked.

## The problem it solves

- Clients can't handle errors reliably if the shape changes by endpoint or framework layer.
- Branching on human messages breaks when the wording changes; codes don't change.
- Error responses are a classic information leak: stack traces, SQL, hostnames, echoed input.
- "It failed" without an ID means searching logs by timestamp and hoping.

## How it works

**RFC 9457 Problem Details** (successor of RFC 7807), media type `application/problem+json`:

| Member | Meaning |
| --- | --- |
| `type` | URI identifying the problem type (Lexis: link to the code's documentation) |
| `title` | Short summary of the type (same for every occurrence) |
| `status` | HTTP status code |
| `detail` | Explanation of *this* occurrence |
| `instance` | Optional URI of this occurrence (not used) |
| extensions | Any extra members. Lexis adds `code`, `request_id`, `errors` |

**Exception handlers** in FastAPI/Starlette map exception types to responses. Lexis registers four:
validation, HTTP errors, `LexisError` (domain errors) and catch-all `Exception`.

**The middleware onion** (outermost first), and why it matters:

```text
ServerErrorMiddleware   ← the Exception (500) handler runs HERE
  RequestIDMiddleware   ← adds X-Request-ID on the way out…
    ExceptionMiddleware ← validation / HTTP / LexisError handlers run here
      router → endpoint
```

A 500 response is produced *outside* `RequestIDMiddleware`, so it would miss the header unless the
handler sets it itself. A test caught exactly that when the header code was removed.

**Request IDs**: generated per request (UUID4 hex), returned in `X-Request-ID`, included in every
problem, and (in #24) in every log line. A caller can send its own for end-to-end tracing, but only
in a safe format, because the value is echoed and logged (a newline could forge a fake log line).

## How Lexis uses it

Real responses (2026-12-20):

```text
GET /nope                    → 404 application/problem+json, code NOT_FOUND, x-request-id 01b48e…
POST /health                 → 405, allow: GET, code METHOD_NOT_ALLOWED
X-Request-ID: my-trace-1     → echoed back
X-Request-ID: bad id <x>     → replaced with a fresh ID
```

Breaks the tests caught: 500 containing the exception text, validation echoing input, the handler not
setting `X-Request-ID` (500s lost it), any incoming ID accepted, the `Allow` header dropped, OpenAPI
advertising `application/json`, and a new code without documentation.

## Pitfalls

- **`httpx.ASGITransport` re-raises app exceptions by default.** Starlette re-raises after sending the
  500 (so servers log it), so a 500 test crashes instead of seeing the response. Use
  `ASGITransport(app=app, raise_app_exceptions=False)`.
- **Pydantic validation errors include `input`.** FastAPI's default 422 echoes what the client sent;
  for text APIs that can be megabytes or personal data.
- **`BaseHTTPMiddleware`** buffers responses and breaks `contextvars` propagation. Write pure ASGI
  middleware for cross-cutting concerns.
- Returning `str(exc)` anywhere in a response.
- Documenting response models FastAPI doesn't actually send (the `application/json` duplicate).

## Interview check

- *What should a 500 response contain?* A generic message and a correlation ID. Never exception text
  or stack traces; those go to logs.
- *Why stable error codes when you have HTTP status?* Status is coarse (many reasons for 400/429);
  codes let clients react precisely without parsing messages.
- *What is RFC 9457?* The IETF standard JSON format for HTTP API errors (`type`, `title`, `status`,
  `detail`, `instance`, plus extensions).
- *Why validate incoming request IDs?* They're reflected into headers and logs; unvalidated values
  allow header or log injection.

## Further reading

- RFC 9457: https://www.rfc-editor.org/rfc/rfc9457
- FastAPI error handling: https://fastapi.tiangolo.com/tutorial/handling-errors/
- Starlette middleware (pure ASGI): https://www.starlette.io/middleware/#pure-asgi-middleware
- OWASP log injection: https://owasp.org/www-community/attacks/Log_Injection
