# 0024: Monthly quotas: usage events in Postgres as the truth, a Redis counter to enforce

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #43

## Context

Rate limits (ADR 0023) cap how *fast* a key sends requests; nothing caps how *much* it processes
over time. A quota needs two properties that pull in different directions: it must be checked on
every request, quickly and atomically, and it must be durable and auditable (it's the basis for any
future billing or usage dashboard, M10). No endpoint processes texts yet (M4), so this issue
builds the mechanism M4 endpoints will call.

## Decision

- **Unit and period:** texts processed, per UTC calendar month (`Month.containing(now)`); the quota
  resets at `00:00:00Z` on the 1st. UTC so every instance and client agrees, with no DST shifts.
- **Limits:** `LEXIS_QUOTA_TEXTS_PER_MONTH` (10 000), overridable per key with the nullable
  `api_keys.monthly_quota` (migration 0003, `CHECK > 0`), set at creation.
- **Truth:** one `usage_events` row per processed request (route template, texts, status,
  request id, `occurred_at` from the same clock that chose the month), committed with the
  endpoint's work. Only 2xx events count.
- **Enforcement:** a Redis counter per key and month (`lexis:quota:{<public_id>}:2027-01`). One Lua
  script adds `texts` only if `used + texts ≤ limit`; a batch that doesn't fit is rejected whole.
- **Rebuildable:** the script never invents a missing counter. It reports it; the app sums the
  month's 2xx events in Postgres and calls again with that seed (`SET` only if still missing), so a
  late seeder never overwrites newer counts. Counters expire 7 days after their month.
- **Charge protocol** (`QuotaService.charge`, a context manager): reserve → run the work → record.
  On failure: roll back the endpoint's own writes, give the reservation back, record the event with
  its error status. Over quota: `429 QUOTA_EXCEEDED`, `Retry-After` = seconds until the reset, the
  reset time in `detail`; nothing processed or recorded.
- **Redis unavailable:** Postgres decides (sum of the month's events). Slower and not atomic, but
  the API stays up and quotas still hold, approximately.
- **`GET /v1/me`** shows `quota: {limit, used, remaining, resets_at}`; reading charges nothing.
- **Clock:** `lexis.core.clock` (moved from the rate limiter), shared by both.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Postgres only (`SELECT SUM` per request) | A range scan per request, and not atomic: concurrent requests overshoot |
| Postgres counter row (`UPDATE ... SET used = used + n WHERE used + n <= limit`) | Atomic and durable, but every request writes the same hot row; Redis is already there for this |
| Redis only | A flush or eviction loses the month's usage; no audit trail |
| Charge after processing | The work is done before we know it was allowed |
| Partial batches (process what fits) | Responses get harder to interpret; clients can split batches themselves |
| Charge failed requests | Clients pay for our errors |
| Fail open with Redis down (like rate limiting) | Postgres can answer, and quotas are closer to billing than rate limits are |
| Rolling 30-day window | Harder to explain, no fixed reset time to show |
| `reset_at` field in the problem body | Changes the shared error shape for one error; `Retry-After` + `detail` suffice |

## Consequences

- Requests in flight while a counter is rebuilt (reserved, not yet recorded) aren't in the seed;
  the counter can be a few texts low until the month ends. Same for concurrent requests while Redis
  is down.
- If a refund fails (Redis lost mid-request), the counter stays high until it's rebuilt; logged as
  `quota_refund_failed`.
- If recording fails after successful work, the request answers 500 and the counter stays charged
  (Postgres is unaffected, so a rebuild corrects it).
- A key's quota can't be edited after creation yet.
- M4 endpoints must use `quota.charge(...)` and document `QUOTA_ERROR_RESPONSES` (AGENTS.md).
