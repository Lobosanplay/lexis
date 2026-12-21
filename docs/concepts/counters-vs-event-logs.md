# Concept: counters vs event logs (and a cache you can rebuild)

- **First used in:** issue #43 · `src/lexis/quota/`, ADR 0024

## In one sentence

Record *what happened* as immutable events, the truth, and keep fast *counters* derived from
them for decisions. If a counter is lost or wrong, rebuild it from the events.

## The problem it solves

A quota needs two different things at once:

| Need | Best served by |
| --- | --- |
| "Can this request go ahead?" on every request, atomically, in under a millisecond | a **counter** (one number, incremented) |
| "What did key X use in December, on which route, and did it fail?" months later, exactly | an **event log** (one row per request) |

A counter alone can't answer "why is this number 9 812?", and it's gone if Redis is flushed. Events
alone mean summing thousands of rows on every request, and two concurrent requests can both read
"9 999" and both go through.

## How it works

```text
request ──► Redis counter (Lua: add if it fits) ──► work ──► INSERT usage_events row
                ▲                                              │
                └──── rebuild: SUM(texts) of the month ◄───────┘   (when the counter is missing)
```

- **Events are append-only facts:** `(key, when, route, texts, status, request_id)`. They're never
  updated, so they're easy to audit and to recompute anything from: monthly totals, per-route
  usage, error rates.
- **The counter is a derived value**, a cache of `SUM(texts)` for one key and month. It holds
  exactly the information needed for the decision, and Redis changes it atomically.
- **Rebuild on miss:** if the counter doesn't exist (first request of the month, or Redis lost
  it), sum the events and seed the counter, but only if it's *still* missing (`SET NX`), so a
  slower request never overwrites a newer count.
- **Reserve, then confirm:** add to the counter *before* the work (so concurrent requests can't
  overshoot), and give it back if the work fails.

This is a small instance of **event sourcing**: state, here the counter, is a fold over events.
It's also the idea behind CQRS, which separates the write model (events) from read models built
for fast queries (counters, dashboards).

## How Lexis uses it

- `QuotaStore` holds the Redis counters (Lua script), and `UsageRepository` holds the
  `usage_events` table.
- `QuotaService.charge()` runs the reserve → work → record protocol. `GET /v1/me` reads the counter,
  rebuilding it if needed.
- [Feature](../features/quotas-and-usage.md) · [ADR 0024](../adr/0024-monthly-quotas.md)

## Pitfalls

- **Treating the cache as the truth:** if Redis is flushed, the month's usage is gone.
- **Seeding with a plain `SET`:** two requests seed at once, and the slower one erases the faster
  one's increments.
- **Different clocks for the counter and the event:** an event stamped by the database's `now()`
  can fall in another month than the counter it was charged to. Lexis stamps events with the
  clock that chose the month.
- **Counting events the counter didn't count,** such as failures. The rebuild must use the same
  rule (2xx only).
- **Forgetting the gap:** work reserved but not yet recorded isn't in a rebuild's sum.

## Interview check

- *Why not just `SELECT SUM` on each request?* Cost grows with usage, and it isn't atomic.
- *Why not just Redis?* It isn't durable, and you can't audit it.
- *What's the source of truth, and why?* The events: you can derive every number from them, but
  not the other way round.

## Further reading

- Martin Fowler, "Event Sourcing": https://martinfowler.com/eaaDev/EventSourcing.html
- Martin Kleppmann, *Designing Data-Intensive Applications*, ch. 11 (derived data, event logs).
