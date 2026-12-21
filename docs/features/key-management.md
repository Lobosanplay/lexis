# Feature: API key management (admin endpoints)

- **Milestone / Issue / PR:** M2 / #41 / see PR for #41
- **Status:** shipped

## What it does

Operators create, list and revoke API keys over HTTP, with the admin token. Procedure:
[runbook](../runbooks/issue-and-revoke-api-keys.md).

## How it works

- `src/lexis/auth/admin.py`: `require_admin` on the whole admin router. `Authorization: Bearer
  <LEXIS_ADMIN_TOKEN>`, compared with `hmac.compare_digest`.
- `src/lexis/api/admin_keys.py`: the three routes, full paths, tag `admin`.
- `src/lexis/auth/repository.py`: `list_page` (keyset pagination) and `revoke` (one atomic `UPDATE ...
  SET revoked_at = coalesce(revoked_at, now()) RETURNING`).

## Contract

| Method and path | Success | Errors |
| --- | --- | --- |
| `POST /admin/keys` `{"name": "...", "rate_limit": 600, "monthly_quota": 250000}` | `201` key + `key` (shown once), `Cache-Control: no-store` | 401, 422 (name 1–100 chars after trimming; `rate_limit` optional, 1–100000; `monthly_quota` optional, 1–100000000; unknown fields rejected) |
| `GET /admin/keys?limit=&cursor=` | `200` `{"items": [...], "next_cursor": ...}` | 401, 422 (`limit` 1–200, `cursor` an existing key id) |
| `POST /admin/keys/{key_id}/revoke` | `200` the key with `revoked_at` | 401, 404 (`NOT_FOUND`), 422 (id format) |

Items: `id` (public id), `name`, `created_at`, `last_used_at` (±5 min), `revoked_at`, `rate_limit` (`null` =
the server default; #42, [rate limiting](rate-limiting.md)), `monthly_quota` (`null` = the server
default; #43, [quotas](quotas-and-usage.md)). Never the secret or the hash. Real responses are in the runbook.

OpenAPI: security scheme `AdminToken`, separate from the clients' `ApiKey`.

## Rules and limits

- A client API key never opens an admin route, and the admin token is not an API key (both tested).
- The admin 401 is the same for a missing, wrong or partial token.
- Revocation takes effect on the next request (authentication reads `revoked_at` each time).
- Revoke is idempotent and keeps the first `revoked_at`. Keys are never deleted.
- Pages: newest first, ordered by `(created_at, id)`; `next_cursor` is the last item's public id. Adding
  keys between page requests neither skips nor repeats any.
- Audit: `lexis.admin` logs `api_key_created` (id, name), `api_keys_listed` (count), `api_key_revoked`
  (id, name), `admin_authentication_failed` (reason). Never a key or the token (tested on the JSON output at
  DEBUG).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_ADMIN_TOKEN` | (required) | Admin bearer token, ≥ 32 characters; placeholder rejected in production |

## How to test it

```bash
uv run pytest tests/integration/test_admin_keys.py tests/unit/test_admin_auth.py \
  tests/contract/test_openapi_security.py
```

Manually: the [runbook](../runbooks/issue-and-revoke-api-keys.md).

## Known limitations / future work

- One shared admin token: no per-operator identity in the audit log, no scopes. Rotating it means changing
  the secret and restarting.
- No rate limit on admin authentication: #42 limits client keys on `/v1` only (ADR 0023).
- The audit trail is the log, not a table.
