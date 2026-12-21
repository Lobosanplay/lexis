# Feature: monthly quotas and usage recording

- **Milestone / Issue / PR:** M2 / #43 / see PR for #43
- **Status:** shipped (mechanism and `GET /v1/me`; charged by the text endpoints from M4)

## What it does

Each API key may process `LEXIS_QUOTA_TEXTS_PER_MONTH` texts per UTC calendar month (10 000 by
default), or its own quota if one was set when it was issued. Every processed request is recorded
in Postgres. `GET /v1/me` shows how much is left.

## How it works

- `src/lexis/quota/service.py`: `QuotaService.charge(texts=n)` reserves, runs the work and records
  the outcome; `status()` feeds `/v1/me`. Endpoints get it as `quota: QuotaDep`.
- `src/lexis/quota/store.py`: Redis counters (Lua script, atomic; seeded from Postgres when
  missing). `src/lexis/quota/repository.py`: `usage_events` rows and the month's sum.
- `src/lexis/quota/months.py`: UTC months.
- Design: [ADR 0024](../adr/0024-monthly-quotas.md) ·
  [concept: counters vs event logs](../concepts/counters-vs-event-logs.md).

How an M4 endpoint will use it:

```python
async def classify(task: str, body: ClassifyRequest, quota: QuotaDep) -> ClassifyResponse:
    async with quota.charge(texts=len(body.texts)):
        result = await run_the_model(task, body.texts)
    return result
```

## Contract

`GET /v1/me` (real output, a key with `monthly_quota: 500`):

```json
{"id": "8RWGUeikpzAVGAZs", "name": "quota-demo", "created_at": "2026-12-21T18:09:44.703664Z",
 "last_used_at": "2026-12-21T18:09:44.799390Z",
 "quota": {"limit": 500, "used": 0, "remaining": 500, "resets_at": "2027-01-01T00:00:00Z"}}
```

Over the quota, a text endpoint answers (from the tests; the clock at 2027-01-15T08:00Z):

```text
HTTP/1.1 429 Too Many Requests
retry-after: 1440000

{"code": "QUOTA_EXCEEDED", "title": "Too Many Requests", "status": 429,
 "detail": "Monthly quota exceeded: 10 of 10 texts used; this request needs 1. The quota resets at 2027-02-01T00:00:00Z.", ...}
```

## Rules and limits

- One text = one unit. A batch is charged whole: if it doesn't fit in what's left, none of it is
  processed (`429`).
- Months are UTC calendar months; `Retry-After` counts the seconds to `00:00:00Z` on the 1st.
- Only successful (2xx) requests count. A failed request is recorded with its status and its
  texts are given back; the endpoint's own unfinished database writes are rolled back.
- Rejected (429) requests aren't recorded: nothing was processed.
- `usage_events` rows: `route` is the template (`/v1/classify/{task}`), `occurred_at` the instant
  that chose the month, `request_id` matches `X-Request-ID`. Never the texts themselves.
- `GET /v1/me` charges nothing. `remaining` never goes below 0, even if the limit was lowered.
- **Redis unavailable:** the month's usage is summed in Postgres instead (slower, not atomic),
  logged as `quota_counter_unavailable` (warning).
- Logs: `quota_exceeded` (info: `used`, `limit`, `texts`), `quota_counter_seeded` (first request
  of a month, or after Redis lost the counter), `quota_refund_failed` (warning).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_QUOTA_TEXTS_PER_MONTH` | 10000 | Texts per key per UTC month (1–100000000) |

Per key: `POST /admin/keys` with `"monthly_quota": 250000` (1–100000000).

## How to test it

```bash
uv run pytest tests/integration/test_quotas.py tests/integration/test_quota_store.py \
  tests/unit/test_quota_months.py
```

Manually (until M4 only `/v1/me`): issue a key with the
[runbook](../runbooks/issue-and-revoke-api-keys.md), then `curl "$BASE/v1/me" -H "Authorization:
Bearer $KEY"`.

## Known limitations / future work

- No endpoint charges texts until M4 (`/v1/classify/{task}`).
- A key's quota can't be changed after creation; no admin usage report yet (M10 dashboard).
- Counts can be a few texts low after a rebuild or during a Redis outage, or high after a failed
  refund (ADR 0024, Consequences).
