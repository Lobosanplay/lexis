# Concept: database connection pooling and timeouts

- **First used in:** issue #37 · `src/lexis/db/engine.py`, ADR 0018

## In one sentence

Opening a Postgres connection is expensive, so the app keeps a small set open and lends them to requests,
with limits so one slow query or a traffic spike can't exhaust the database.

## The problem it solves

A new connection costs a TCP handshake, TLS, authentication and a Postgres backend process (several ms and
several MB each). Opening one per request wastes time; opening unlimited ones crashes Postgres
(`max_connections`, 100 by default).

## How it works

```text
request ─┐                       ┌─ conn 1 ─┐
request ─┼─ checkout ─▶ pool ────┼─ conn 2 ─┼─▶ Postgres
request ─┘   (wait ≤ timeout)    └─ …       ┘
          ◀── checkin (returned, kept open)
```

| Knob | Lexis | Meaning |
| --- | --- | --- |
| `pool_size` | 5 | Connections kept open |
| `max_overflow` | 5 | Extra connections under load, closed when returned |
| `pool_timeout` | 5 s | How long a request waits for a free connection before failing |
| `pool_pre_ping` | on | Test a connection before lending it; replace it if Postgres restarted |
| `statement_timeout` | 5000 ms | Postgres cancels any statement running longer |

**Capacity math.** Each app process can hold `pool_size + max_overflow` = 10 connections. With N
processes, N × 10 must stay below Postgres's limit (minus admin/migration connections). Fly's small
Postgres allows few connections, so this matters in M11.

**Timeouts at two levels.** `pool_timeout` bounds waiting *for* a connection; `statement_timeout` bounds
time *on* one. Without the second, one runaway query holds a connection forever, and enough of them starve
the pool.

## How Lexis uses it

- `/ready` runs `SELECT 1` through the pool: three probes left 1 idle connection and 0 checked out (reused).
- Postgres stopped → `/ready` 503 `ConnectionRefusedError`; started again → 200 without restarting the app
  (pre-ping discarded the dead connection).
- `SELECT pg_sleep(2)` with a 100 ms statement timeout raises "canceling statement due to statement timeout".
- A check cancelled by `asyncio.wait_for` still leaves 0 checked-out connections.

## Pitfalls

- A pool per request (or `NullPool` in production): you pay connection setup on every request.
- No `pool_timeout`: requests queue silently when the pool is exhausted.
- Holding a connection across slow non-DB work (HTTP calls, model inference): release it first.
- Forgetting `dispose()` at shutdown: connections left for Postgres to time out.

## Interview check

- *Why pool connections?* Setup cost and Postgres's connection limit.
- *What happens when the pool is exhausted?* Requests wait up to `pool_timeout`, then fail.
- *How do you protect the pool from slow queries?* A server-side statement timeout.

## Further reading

- SQLAlchemy pooling: https://docs.sqlalchemy.org/en/20/core/pooling.html
- Postgres `statement_timeout`: https://www.postgresql.org/docs/current/runtime-config-client.html
