# 0011: Postgres and Redis client libraries (asyncpg, redis-py)

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #22
- **Amends:** ADR 0007 (the Postgres driver, deferred to M2, is chosen now)

## Context

`/ready` needs to talk to Postgres and Redis. The same libraries will be used by SQLAlchemy async
(M2), rate limiting (M2) and arq jobs (M6), so this choice outlives the probe.

## Decision

- **Postgres: asyncpg 0.32** (runtime). It's the standard driver for SQLAlchemy's async engine
  (`postgresql+asyncpg://`). Type information comes from **asyncpg-stubs 0.32** (dev group), whose
  version range (`asyncpg>=0.32,<0.33`) tracks asyncpg's, so bump both together.
- **Redis: redis-py 8.2** (`redis.asyncio`, runtime). It ships `py.typed`, and arq builds on it.
- One narrow, commented `pyright: ignore[reportUnknownMemberType]` on `ping()`: redis-py annotates its
  return type but not its `**kwargs`, and no stubs exist (ADR 0002 policy: scoped and explained).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| psycopg 3 (async) | Solid and also supported by SQLAlchemy; asyncpg is faster and more common in async stacks |
| aioredis | Merged into redis-py years ago; unmaintained |
| Ignoring asyncpg's missing types | Strict pyright would need ignores on every call; stubs fix it at the source |
| Loosening pyright for asyncpg | Would hide real type errors in all DB code |

## Consequences

- Dependabot bumps of asyncpg may need a matching asyncpg-stubs bump (the version range enforces it).
- M2's SQLAlchemy URL uses `postgresql+asyncpg://`; `Settings.database_dsn()` stays driver-neutral
  and M2 adds the suffix.
- Redis URLs with `rediss://` (TLS, e.g. Upstash on Fly) work with the same client.
