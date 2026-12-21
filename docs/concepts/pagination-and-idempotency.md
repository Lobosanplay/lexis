# Concept: keyset pagination and idempotent operations

- **First used in:** issue #41 · `src/lexis/auth/repository.py`, `src/lexis/api/admin_keys.py`, ADR 0022

## In one sentence

Page through data by remembering *where you stopped* (not how many rows you skipped), and design writes so
that repeating them is harmless.

## The problem it solves

- A list endpoint that returns everything grows without bound. `OFFSET 1000 LIMIT 50` makes the database
  read and discard 1000 rows, and if rows are added between two requests, a client skips or repeats
  some.
- Networks fail after the server acted but before the client heard back. The client retries. If the
  operation isn't safe to repeat, the retry causes a second effect or a misleading error.

## How it works

**Keyset (cursor) pagination.** Sort by a unique key, return the last item's key as the cursor, and ask for
rows *after* it:

```sql
SELECT ... FROM api_keys
WHERE (created_at, id) < (:cursor_created_at, :cursor_id)   -- row comparison
ORDER BY created_at DESC, id DESC
LIMIT 51                                                    -- limit + 1
```

- The sort key must be **unique**: `created_at` alone can tie (keys created in one transaction share
  `now()`), so `id` breaks ties.
- Fetch `limit + 1` rows: if the extra one exists there's a next page, and no `COUNT(*)` is needed.
- An index on the sort columns lets the database jump straight to the cursor.

| | OFFSET | Keyset |
| --- | --- | --- |
| Deep pages | reads all skipped rows | seeks directly |
| Rows added meanwhile | skips or repeats | stable |
| Jump to page 37 | yes | no (only next) |

**Idempotency.** An operation is idempotent if doing it twice leaves the same state as doing it once.
`revoke` is: `SET revoked_at = coalesce(revoked_at, now())` keeps the first time, and a second call answers
`200` with the same key. Creating a key is *not* idempotent (each call issues a new key). APIs that need
safe retries for creation use an idempotency key header, which Lexis doesn't need yet.

## How Lexis uses it

- `GET /admin/keys?limit=&cursor=`, tested by walking five keys in pages of two. There's no index on
  `(created_at, id)` yet: with tens of keys, sorting is trivial. Add one in a migration if keys reach the
  thousands.
- `POST /admin/keys/{id}/revoke`, idempotent by one atomic `UPDATE`.

## Pitfalls

- A non-unique sort key: rows with equal values get skipped or duplicated across pages.
- Testing time-ordered behaviour inside one database transaction: Postgres's `now()` is the transaction's
  start time, so every row gets the same timestamp (Lexis tests set times explicitly).
- Making "already done" an error (`409`) where a retry is expected.

## Interview check

- *Why not OFFSET?* Cost grows with depth, and concurrent inserts shift pages.
- *What makes a cursor correct?* A unique, stable sort key.
- *Idempotent vs safe?* Safe means no side effects (GET); idempotent means repeating has no *extra* effect
  (PUT, DELETE, Lexis's revoke).

## Further reading

- Markus Winand, "We need tool support for keyset pagination": https://use-the-index-luke.com/no-offset
- RFC 9110 §9.2.2, idempotent methods: https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2
