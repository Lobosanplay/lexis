# 0023: Rate limiting: a sliding-window counter in Redis, atomic in Lua, failing open

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #42

## Context

Since #40 every `/v1` request belongs to an API key, but nothing stops one key from sending
thousands of requests a second and starving everyone else (M4 adds CPU-heavy inference). The
limit must hold across several API instances, so the counters can't live in process memory: Redis
is already part of the stack (ADR 0001, `/ready` checks it).

## Decision

- **Algorithm: sliding-window counter.** Two fixed-window counters per key, current and previous.
  The previous one counts in proportion to its overlap with the sliding window ending now:
  `used = previous × (window − elapsed) / window + current`. Constant memory per key; an
  approximation that assumes the previous window's requests were spread evenly.
- **Atomic:** one Lua script reads both counters, decides, increments and sets the expiry. Redis
  runs a script without interleaving other commands, so concurrent requests can't overshoot (a
  read-then-increment from Python let 30 of 30 concurrent requests through a limit of 10, tested
  as a deliberate break). Called with `EVALSHA`, falling back to `EVAL` (redis-py `register_script`).
- **Exact integer arithmetic** in milliseconds, multiplied through by the window, with one `floor`
  at the end: the boundaries are exact, and `Retry-After` is computed in closed form, rounded up.
- **Rejected requests don't count**, so waiting `Retry-After` is always enough, however often the
  client retried meanwhile.
- **Clock from the app** (Unix ms, injectable), not Redis `TIME`: tests move time without
  sleeping. Instances need NTP-synchronised clocks; a few ms of skew only shifts a boundary.
- **Keys:** `lexis:rl:{<public_id>}:<window number>`. The public id, never the secret; `{...}` is a
  Redis Cluster hash tag so both windows of a key share a node. `PEXPIRE` 2 windows: each counter
  is needed for its own window and the next, then deletes itself.
- **Fail open:** if Redis errors or times out, the request is served without rate-limit headers and
  `rate_limit_unavailable` is logged (warning). Redis client: 250 ms timeouts
  (`LEXIS_REDIS_TIMEOUT_S`) and **no retries** (redis-py's default of 3 with backoff added seconds
  per request while Redis was down).
- **Placement:** `enforce_rate_limit` on the `/v1` router, after authentication. Unauthenticated
  requests get their 401 and count against nothing; `/admin` and the probes aren't limited.
- **Limits:** `LEXIS_RATE_LIMIT_REQUESTS` (60) per `LEXIS_RATE_LIMIT_WINDOW_S` (60), overridable per
  key with the nullable `api_keys.rate_limit` (migration 0002, `CHECK > 0`), set at creation.
- **Headers:** draft-ietf-httpapi-ratelimit-headers-12 on every counted response:
  `RateLimit-Policy: "default";q=<limit>;w=<window>` and `RateLimit: "default";a=<available>;w=<s>`;
  `w` is the policy window on success and the wait on a 429 (the draft says `Retry-After` must not
  end before the effective window). A 429 is our Problem Details `RATE_LIMITED` with `Retry-After`.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Fixed window | Allows 2× the limit across a boundary (end of one window + start of the next; tested) |
| Sliding log (sorted set of timestamps) | Exact, but memory and work grow with the limit per key |
| Token bucket / GCRA | Fine algorithms (GCRA is one key and exact); harder to explain against the issue's "sliding window" and to map onto `q`/`w` headers. Revisit if bursts need tuning separately |
| Python read-then-`INCR` (or `MULTI`) | Not atomic across the read and the decision; `WATCH` retries under contention |
| Redis `TIME` in the script | One clock for all instances, but tests would have to sleep |
| Fail closed (`503`) | A Redis outage would take the whole API down for a protective feature |
| Count rejected requests | Punishes clients that retry; `Retry-After` would no longer be reliable |
| Older header drafts (`X-RateLimit-*`, `RateLimit-Remaining`/`-Reset`) | Superseded; draft 12 is current (expires May 2027) and may still change |
| Rate limit in a middleware | Runs before authentication: it would need its own key parsing |

## Consequences

- `Retry-After` can exceed the window: a full window keeps counting into the next one in proportion,
  so the worst wait is almost two windows (seen live: 78 s with a 60 s window).
- While Redis is down, limits aren't enforced; `/ready` reports it and the log shows each request.
- Headers set by the dependency are lost if a later step fails (e.g. a `422`) or an endpoint
  returns a `Response` itself.
- If the draft changes, the header format changes with it (one function, `rate_limit_headers`).
- IP-based limiting for unauthenticated traffic (e.g. 401 floods) is not covered; a reverse proxy
  or Fly's edge is the place for it (M11).
