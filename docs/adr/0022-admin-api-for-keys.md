# 0022: Admin API for keys: a shared admin token, unversioned `/admin` routes, keyset pagination

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #41

## Context

Since #40 every `/v1` request needs a key, but keys could only be created from Python. Operators need to
issue, list and revoke keys without database access, safely, and with a record of what was done. M2's
plan chose a single `LEXIS_ADMIN_TOKEN` over operator accounts (accounts are out of scope, AGENTS.md §2).

## Decision

- **Token:** `LEXIS_ADMIN_TOKEN`, a required `SecretStr` (≥ 32 chars, placeholder rejected in production),
  sent as `Authorization: Bearer`, compared with `hmac.compare_digest`. Its own OpenAPI scheme
  `AdminToken`. `require_admin` sits on the admin router; a contract test requires it there and the scheme
  on every `/admin` operation.
- **Routes:** `POST /admin/keys`, `GET /admin/keys`, `POST /admin/keys/{key_id}/revoke`. Not versioned
  (operator tool, like the probes, ADR 0010); full paths, tag `admin`.
- **Create:** returns the plaintext key once with `Cache-Control: no-store`; commits explicitly.
- **Revoke:** idempotent, `200` with the key; `revoked_at = coalesce(revoked_at, now())` in one `UPDATE`
  keeps the first time. Revoke is a `POST` to a sub-resource, not `DELETE`, because nothing is deleted.
- **List:** keyset pagination on `(created_at, id)` descending, `limit` 1–200 (default 50), cursor = last
  item's public id, one extra row fetched to know whether a next page exists. An unknown cursor is a
  regular `VALIDATION_ERROR` on `query.cursor`.
- **Audit:** structured log events on `lexis.admin` with the key's public id; never secrets.
- **Nullable response fields default to `None`.** FastAPI drops `None` from the whole OpenAPI document
  (`jsonable_encoder(..., exclude_none=True)` in `get_openapi`), so a required nullable field could never
  be shown as `null` in an example. Responses still always include them (tested).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Optional token (admin disabled when unset) | A silently disabled admin API is easy to miss; one rule for all secrets |
| Admin auth with a client key plus an "admin" flag | One leaked client key could become an admin; mixes two trust levels |
| `/v1/admin/...` | Would fall under the client-key dependency and the public contract's versioning |
| `DELETE /admin/keys/{id}` | Implies deletion; keys are kept for their usage history |
| `409` on a second revoke | A retried request after a timeout would look like a failure |
| OFFSET pagination | Skips or repeats rows when keys are added between pages; slower on deep pages |
| An opaque encoded cursor | The public id is already public; encoding it adds nothing |
| An audit table | More schema and code for something logs cover until there are several operators |

## Consequences

- Anyone with the admin token can issue keys: store it like a root password, rotate by changing the secret.
- No per-operator attribution in the audit log until operator identities exist (out of scope).
- Revocation is effective on the next request, with no cache to invalidate.
- `api_keys` has no index on `(created_at, id)`; the list sorts in memory, which is fine for tens or
  hundreds of keys. A migration adds the index if that changes.
- In tests, Postgres's `now()` is frozen for the whole test (one transaction), so time-dependent tests set
  timestamps explicitly.
