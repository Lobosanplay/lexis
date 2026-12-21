# Feature: per-key rate limiting

- **Milestone / Issue / PR:** M2 / #42 / see PR for #42
- **Status:** shipped

## What it does

Every API key may send at most `LEXIS_RATE_LIMIT_REQUESTS` requests to `/v1` per sliding window
of `LEXIS_RATE_LIMIT_WINDOW_S` seconds (60 per 60 s by default), or its own limit if one was set
when it was issued. Over the limit, the API answers `429` and says when to retry.

## How it works

- `src/lexis/ratelimit/limiter.py`: `RateLimiter.hit` runs a Lua script on Redis (sliding-window
  counter, atomic) and returns a `Decision`. `connect_redis` builds the client: 250 ms timeouts,
  no retries.
- `src/lexis/ratelimit/dependencies.py`: `enforce_rate_limit`, on the `/v1` router after
  `get_principal`, sets the headers or raises `RateLimitedError`.
- `src/lexis/main.py`: one Redis client per app (`app.state.redis`), closed on shutdown.
- Algorithm and trade-offs: [concept](../concepts/rate-limiting-algorithms.md),
  [ADR 0023](../adr/0023-rate-limiting.md).

## Contract

On every `/v1` response that was counted (real output, limit 3):

```text
HTTP/1.1 200 OK
ratelimit-policy: "default";q=3;w=60
ratelimit: "default";a=2;w=60
```

Over the limit:

```text
HTTP/1.1 429 Too Many Requests
content-type: application/problem+json
ratelimit-policy: "default";q=3;w=60
ratelimit: "default";a=0;w=78
retry-after: 78

{"type": ".../errors.md#rate_limited", "title": "Too Many Requests", "status": 429,
 "detail": "Rate limit exceeded: 3 requests per 60 s. Retry after 78 s.",
 "code": "RATE_LIMITED", "request_id": "6444410777f340ff8d5cd7fc1e836284"}
```

| Header | Meaning |
| --- | --- |
| `RateLimit-Policy` | `q` requests per `w` seconds for this key |
| `RateLimit` | `a`: requests available right now; `w`: the window, or on a 429 the wait |
| `Retry-After` | (429 only) seconds to wait, rounded up; waiting this long is always enough |

The headers follow draft-ietf-httpapi-ratelimit-headers-12 (not yet an RFC).

## Rules and limits

- Only authenticated `/v1` requests count: a bad key gets `401` first, and `/admin` and the probes
  are not limited.
- Each key has its own counters (Redis keys named by the public id, never the secret).
- Rejected requests don't count.
- `Retry-After` can be longer than the window: up to almost two windows when a full window's
  requests are still fading out.
- A per-key limit is set when the key is issued: `POST /admin/keys` with `"rate_limit": 600`
  (1–100000). It can't be changed afterwards yet; issue a new key instead.
- **Redis unavailable:** requests are served without rate-limit headers (fail open), each logs
  `rate_limit_unavailable` (warning), and `/ready` returns 503.
- Logs: `rate_limited` (info) with `api_key_id`, `limit` and `retry_after_s`.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_RATE_LIMIT_REQUESTS` | 60 | Requests per window per key (1–100000) |
| `LEXIS_RATE_LIMIT_WINDOW_S` | 60 | Window in seconds (1–86400) |
| `LEXIS_REDIS_TIMEOUT_S` | 0.25 | Redis connect/command timeout; slower means served without a limit |

## How to test it

```bash
uv run pytest tests/integration/test_rate_limiter.py tests/integration/test_rate_limiting.py
```

Manually (limit 3 to see it quickly), with a key from the
[runbook](../runbooks/issue-and-revoke-api-keys.md):

```bash
LEXIS_RATE_LIMIT_REQUESTS=3 uv run uvicorn --factory lexis.main:create_app --port 8000
for i in 1 2 3 4; do curl -s -D - -o /dev/null "$BASE/v1/me" -H "Authorization: Bearer $KEY" \
  | grep -iE "^HTTP|^ratelimit|^retry-after"; done
```

## Known limitations / future work

- No limit on unauthenticated traffic (401 floods): for a reverse proxy or the edge (M11).
- One policy per key. Bursts can't be tuned separately (a token bucket would allow that).
- A key's own limit can't be edited after creation.
- Headers are lost on a later failure (e.g. a `422` on a future body) or if an endpoint returns its
  own `Response`.
