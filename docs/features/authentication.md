# Feature: API key authentication and `GET /v1/me`

- **Milestone / Issue / PR:** M2 / #40 / see PR for #40
- **Status:** shipped

## What it does

Every `/v1` request must send an API key as `Authorization: Bearer lx_...`. Requests without a valid,
active key get a 401. `GET /v1/me` tells a client which key it's using. Probes (`/health`, `/ready`) stay
open.

## How it works

- `src/lexis/auth/dependencies.py`: `get_principal` is a dependency on the whole `/v1` router
  (`src/lexis/api/v1.py`), so every `/v1` endpoint is protected without opting in. Steps:
  1. Read the Bearer credential (`HTTPBearer(auto_error=False)`; the scheme is case-insensitive).
  2. `parse_key`: format and checksum, no database (ADR 0020).
  3. `ApiKeyRepository.by_public_id`: one indexed lookup.
  4. `verify`: HMAC with the pepper, `hmac.compare_digest`.
  5. Reject revoked keys.
  6. Bind `api_key_id=<public id>` into the logging context.
  7. Refresh `last_used_at` if it's older than the interval (a conditional `UPDATE`, own commit).
- Endpoints that need the caller declare `principal: PrincipalDep`. FastAPI caches the result per request,
  so the key is looked up once (tested).
- `src/lexis/api/me.py`: `GET /v1/me`.

## Contract

`GET /v1/me` with a valid key (real output):

```json
{"id": "Fi86f5GEPQDvO4BI", "name": "devlog-demo",
 "created_at": "2026-12-21T17:10:46.970121Z", "last_used_at": "2026-12-21T17:10:53.464981Z"}
```

`id` is the key's public id. The internal row id and the secret are never returned. Since #43 the
response also has a `quota` object ([quotas and usage](quotas-and-usage.md)).

Without a valid key (real output):

```text
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
content-type: application/problem+json

{"type":".../errors.md#unauthorized","title":"Unauthorized","status":401,
 "detail":"A valid API key is required: send `Authorization: Bearer lx_...`.",
 "code":"UNAUTHORIZED","request_id":"3726ff1e90e2498bb53a4fe7f12a9223"}
```

The response is **identical** (apart from `request_id`) for a missing header, another scheme, an empty
Bearer, a malformed key, a bad checksum, an unknown key, a wrong secret and a revoked key. The server
logs why: `authentication_failed reason=missing|malformed|unknown|wrong_secret|revoked`.

OpenAPI: security scheme `ApiKey` (HTTP bearer). Every `/v1` operation lists it and documents the 401.
In Swagger UI (`/docs`), "Authorize" takes the key.

## Rules and limits

- Authentication runs **before** body validation: a request without a key gets 401, never 422, so it
  learns nothing about the schema. Exception: a body that isn't valid JSON gets
  `422 json_invalid` first, because FastAPI decodes JSON before running dependencies (ADR 0021).
- The body-size limit (413) is checked before authentication, by middleware (ADR 0015).
- `last_used_at` is written at most once per `LEXIS_API_KEY_LAST_USED_INTERVAL_S` per key. The live check
  above shows two requests 10 ms apart with the same value. Concurrent requests write once at most (the
  `UPDATE` has the condition in its `WHERE`).
- Logs carry `api_key_id` (the public id) on every line of an authenticated request, including the
  access log. The key, the secret and the `Authorization` header are never logged (tested on the real JSON
  output).
- Routes declare full paths (`/v1/me`), and routers have no `prefix`, so access logs record the full
  route template (`tests/unit/test_route_templates.py`).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_API_KEY_PEPPER` | (required) | HMAC key for stored hashes (ADR 0020) |
| `LEXIS_API_KEY_LAST_USED_INTERVAL_S` | `300` | Minimum seconds between `last_used_at` writes for one key (1–86400) |

## How to test it

```bash
uv run pytest tests/integration/test_auth.py tests/contract/test_openapi_security.py \
  tests/unit/test_route_templates.py
```

Until the admin endpoints exist (#41), a key can only be issued from Python (`ApiKeyRepository.add` with
`generate_key()` and `hash_secret()`). Then:

```bash
curl -s -H "Authorization: Bearer $KEY" localhost:8000/v1/me
curl -si localhost:8000/v1/me     # 401 + WWW-Authenticate: Bearer
```

## Known limitations / future work

- Issuing and revoking keys: admin endpoints in #41.
- Quota and usage fields in `/v1/me`: #43 (added without breaking clients).
- A per-key rate limit: #42. Until then, nothing slows down repeated failed attempts. A failed attempt
  costs one indexed lookup, and guessing a 256-bit secret is hopeless anyway.
