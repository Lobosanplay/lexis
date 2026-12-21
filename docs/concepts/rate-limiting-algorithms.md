# Concept: rate-limiting algorithms (and atomic Redis scripts)

- **First used in:** issue #42 · `src/lexis/ratelimit/limiter.py`, ADR 0023

## In one sentence

Count each client's recent requests in a shared store and refuse the ones over a limit, telling the
client when to come back.

## The problem it solves

One client (a bug in a loop, a scraper, a leaked key) can use all the capacity and slow everyone
else down. Rate limiting caps each client. Its counters must live outside the API process (Lexis
uses Redis) so that every instance sees the same numbers.

## How it works

Four common algorithms, with a limit of 10 per 10 s:

| Algorithm | State per client | Idea | Weakness |
| --- | --- | --- | --- |
| Fixed window | 1 counter | count per calendar window (`12:00:00–12:00:10`) | 10 at 12:00:09 + 10 at 12:00:10 = 20 in 1 s |
| Sliding log | 1 timestamp per request | count timestamps newer than `now − 10 s` | memory grows with the limit |
| **Sliding-window counter** | 2 counters | fixed windows, the previous one weighted by its overlap | assumes the previous window's requests were evenly spread |
| Token bucket / GCRA | 1–2 values | tokens refill at a steady rate; a request spends one | burst size and rate are separate knobs to explain |

**Sliding-window counter**, worked example: window 10 s, limit 10, 8 requests in the previous
window, 3 so far in this one, 4 s into it. The sliding window (the last 10 s) still covers 6 s of
the previous window, so `used = 8 × 6/10 + 3 = 7.8`. A request is allowed if `used + 1 ≤ 10`.

**When can a rejected client retry?** Solve for the time `t` when the previous window's weight has
faded enough. That gives Lexis's exact `Retry-After`. If the current window alone is full, the wait
reaches into the next window, where today's count becomes "previous" and fades in turn. So the
wait can be **longer than the window**, up to almost two windows.

**Why atomic?** "Read the count, compare, increment" as three separate commands lets two
concurrent requests both read 9 and both get in. Redis runs a **Lua script** as one indivisible
step: no other command runs in between. Lexis's test fires 30 concurrent requests at a limit of 10:
with the script, exactly 10 get in; with read-then-increment from Python, all 30 did.

```lua
-- KEYS[1] current counter, KEYS[2] previous; all values in ms, multiplied through by `window`
if previous * overlap + (current + 1) * window <= limit * window then
  current = redis.call('INCR', KEYS[1])
  if current == 1 then redis.call('PEXPIRE', KEYS[1], 2 * window) end
```

**Fail open or closed?** If the store is down, you either serve the request without a limit (fail
open) or refuse it (fail closed). It depends on what the limit protects: capacity, which favours
open, or security, like login attempts, which favours closed.

## How Lexis uses it

- `RateLimiter.hit(public_id, limit=, window_s=)` runs the script and returns a `Decision`.
- `enforce_rate_limit` on the `/v1` router turns it into headers or a 429.
- [Feature page](../features/rate-limiting.md) · [ADR 0023](../adr/0023-rate-limiting.md)

## Pitfalls

- **Counting rejected requests:** clients that retry never recover on schedule.
- **No expiry on counters:** Redis fills with dead keys.
- **Rounding `Retry-After` down:** clients come back too early and are rejected again.
- **Floating point on the boundary:** `0.1 + 0.2 > 0.3`. Lexis keeps integers until one final
  `floor`.
- **Retries in the store client:** with fail open, each retry only delays the request.
- **Testing with real time:** tests either sleep or flake. Inject a clock instead.

## Interview check

- *Why not a fixed window?* It allows twice the limit across a boundary.
- *Why a Lua script and not MULTI/EXEC?* `MULTI` queues commands but can't branch on a value it
  just read. A script can, atomically.
- *What does `Retry-After` promise?* That a request after that many seconds will be counted
  afresh, assuming no other requests in between.

## Further reading

- Cloudflare, "How we built rate limiting capable of scaling to millions of domains":
  https://blog.cloudflare.com/counting-things-a-lot-of-different-things/
- Redis docs, scripting with Lua: https://redis.io/docs/latest/develop/programmability/eval-intro/
- IETF draft, RateLimit header fields for HTTP:
  https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/
