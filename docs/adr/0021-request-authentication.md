# 0021: Request authentication: a Bearer API key dependency on the `/v1` router

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #40

## Context

ADR 0020 defined the key format, hashing and verification. Every `/v1` request now has to be tied to an
active key, without leaking which keys exist, without a database write on every request, and without
an endpoint being able to forget the check.

## Decision

- **Where:** a FastAPI dependency (`get_principal`) on the `/v1` router (`dependencies=[...]`), not per
  endpoint. A contract test requires every `/v1` operation in the schema to carry the `ApiKey` security
  requirement and a 401 response; another keeps the probes open.
- **Transport:** `Authorization: Bearer <key>` (RFC 6750), read with `HTTPBearer(auto_error=False)` so the
  401 is ours (Problem Details, `UNAUTHORIZED`, `WWW-Authenticate: Bearer`). Declared in OpenAPI as the
  `ApiKey` HTTP bearer scheme.
- **One response for every failure** (missing, other scheme, malformed, bad checksum, unknown, wrong
  secret, revoked), compared byte for byte in a test apart from `request_id`. The reason goes to the
  log only.
- **No timing equalisation** for unknown keys: the difference is one HMAC (about 1 µs) next to a
  database lookup of milliseconds, and the public id isn't secret.
- **`last_used_at`:** checked against the row already loaded, so most requests issue no `UPDATE`. When it's
  stale (default 300 s, `LEXIS_API_KEY_LAST_USED_INTERVAL_S`), a conditional `UPDATE ... WHERE last_used_at
  IS NULL OR last_used_at < :cutoff RETURNING` runs and commits before the endpoint.
- **Logging:** `api_key_id` (the public id) is bound into structlog's contextvars, so it's on every line
  of the request, including the access log written afterwards.
- **Routes declare full paths; routers have no `prefix`.** FastAPI 0.168 includes routers lazily, and for a
  prefixed router `scope["route"].path` is the relative path (`/me`). The full template is only
  available through private internals (`scope["fastapi"]["effective_route_context"]`). A test checks
  every operation's access-log route against the schema.
- **`GET /v1/me`** returns the public id, name, `created_at` and `last_used_at`. Quota and usage come
  with #43.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| A dependency on each endpoint | One forgotten dependency is an open endpoint |
| Auth middleware (pure ASGI) | Runs before routing: no OpenAPI security, no access to the request session through DI. Its only gain (401 before JSON decoding) is small |
| `HTTPBearer()` with `auto_error=True` | FastAPI's own error body, not Problem Details |
| `X-API-Key` header | Bearer is the standard (RFC 6750) and what clients and Swagger UI expect |
| Different messages per failure | Lets anyone probe which public ids exist or are revoked |
| A dummy HMAC for unknown keys | Code against a non-threat (see above) |
| `last_used_at` on every request | A write per request, contention on hot keys |
| Throttling `last_used_at` in Redis | Another dependency in the auth path for a timestamp that tolerates minutes of error |
| Reading the template from FastAPI internals | Private, and would break silently on an upgrade |
| Router prefixes plus a template lookup table built at startup | Reimplements routing to work around one behaviour |

## Consequences

- New `/v1` routes are authenticated by default. Anything public must live outside the `/v1` router, on
  purpose.
- A request with broken JSON gets `422 json_invalid` before authentication. It reveals only that the body
  isn't JSON.
- `last_used_at` can be up to the interval old; the admin views (#41) say "last used (±5 min)".
- Coverage needs `concurrency = ["greenlet", "thread"]`: the async ORM runs I/O in greenlets, and without
  it the lines after a database `await` were reported as never run.
- The test `db_session` now uses `expire_on_commit=False` like the app, tested against the app's
  sessionmaker; reading attributes after a commit failed only in tests before.
