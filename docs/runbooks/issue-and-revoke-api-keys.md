# Runbook: issue, list and revoke API keys

## When to use this

- A new client (person, app, the playground) needs access to `/v1`.
- A key leaked (pasted in a chat, committed, seen in a log), or its owner no longer needs it.
- You want to see which keys exist and when each was last used.

## Before you start

- The admin token (`LEXIS_ADMIN_TOKEN`): locally in `.env`; in production in the secret store
  (`fly secrets`, M11). Treat it like a root password: whoever has it can issue keys.
- The API running: locally `uv run uvicorn --factory lexis.main:create_app` (port 8000), or the compose
  image.
- Set up the shell (locally, the token comes from `.env`; nothing is printed):

  ```bash
  BASE=http://127.0.0.1:8000
  ADMIN="$(grep '^LEXIS_ADMIN_TOKEN=' .env | cut -d= -f2-)"
  ```

## Steps

1. **Issue a key** with a name that says who or what uses it:

   ```bash
   curl -s -X POST "$BASE/admin/keys" -H "Authorization: Bearer $ADMIN" \
     -H "Content-Type: application/json" -d '{"name": "playground"}'
   ```

   Response `201`, with `Cache-Control: no-store`:

   ```json
   {"id": "BgYf8jhPQymuYVLY", "name": "runbook-demo", "created_at": "2026-12-21T17:31:56.360408Z",
    "last_used_at": null, "revoked_at": null, "key": "lx_BgYf8jhPQymuYVLY_…"}
   ```

   **`key` is shown only here.** Hand it to the client through a secret channel (a password manager, not
   chat or email). If it's lost, issue a new key and revoke the old one. For the checks below, keep
   them in the shell: `ID=<id>` and `KEY=<key>` (don't put the key in shell history on shared machines).

   Optional: `"rate_limit": 600` gives the key its own requests-per-window limit instead of
   `LEXIS_RATE_LIMIT_REQUESTS` ([rate limiting](../features/rate-limiting.md)), and
   `"monthly_quota": 250000` its own texts per month instead of `LEXIS_QUOTA_TEXTS_PER_MONTH`
   ([quotas](../features/quotas-and-usage.md)). Neither can be changed later; issue a new key instead.

2. **List keys** (newest first; revoked ones included):

   ```bash
   curl -s "$BASE/admin/keys?limit=10" -H "Authorization: Bearer $ADMIN"
   ```

   If `next_cursor` isn't `null`, fetch the next page with `&cursor=<next_cursor>`.

3. **Revoke a key** by its `id` (the public id, also shown by `/v1/me`):

   ```bash
   curl -s -X POST "$BASE/admin/keys/$ID/revoke" -H "Authorization: Bearer $ADMIN"
   ```

   It stops working on the next request. Revoking again is harmless and keeps the first `revoked_at`.

## Verify

```bash
curl -s "$BASE/v1/me" -H "Authorization: Bearer $KEY"                          # before: 200 + the key
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/v1/me" -H "Authorization: Bearer $KEY"   # after revoke: 401
```

The log has `api_key_created` / `api_keys_listed` / `api_key_revoked` events on `lexis.admin` with
`api_key_id`, never a key or the token.

## Roll back

A revocation can't be undone (by design: a leaked key must stay dead). Issue a new key instead. Keys are
never deleted, so their history stays.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `401` on `/admin/...` | Wrong or missing admin token, or a client key was used | Use `LEXIS_ADMIN_TOKEN`; client keys never open admin routes |
| `422` on revoke | The id isn't 16 letters/digits (e.g. the full `lx_…` key was pasted) | Use only the `id` field |
| `404` on revoke | No key with that id | Check with the list |
| `422` with `cursor` | The cursor names no key | Start again without `cursor` |
| App won't start: `set LEXIS_ADMIN_TOKEN` | The token is required | `python -c "import secrets; print(secrets.token_urlsafe(48))"` into the secret store |

## Related

- [Feature: key management](../features/key-management.md) · [ADR 0022](../adr/0022-admin-api-for-keys.md)
- [Feature: authentication](../features/authentication.md)
