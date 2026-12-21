# 0018: Data access: async SQLAlchemy ORM, repositories, explicit commits, transactional tests

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #37

## Context

M2 stores API keys and usage in Postgres, and later milestones add jobs and models. ADR 0001 chose
SQLAlchemy 2 async + Alembic; ADR 0007 left the driver suffix for M2; ADR 0011 chose asyncpg. We need a
pattern every feature follows: how sessions live, who commits, how queries are organised, and how
database tests stay fast and independent.

## Decision

- **Engine** (`lexis.db.engine`): one `AsyncEngine` per app, created in `create_app` (no connection opened)
  and disposed in the lifespan shutdown. URL from `Settings.database_dsn()`, normalised to
  `postgresql+asyncpg` (`postgres://` accepted; other schemes rejected). Pool: `LEXIS_DB_POOL_SIZE` (5),
  `LEXIS_DB_MAX_OVERFLOW` (5), `LEXIS_DB_POOL_TIMEOUT_S` (5), `pool_pre_ping`. Server-side
  `statement_timeout` from `LEXIS_DB_STATEMENT_TIMEOUT_MS` (5000) and `application_name=lexis`.
- **Models**: SQLAlchemy ORM, typed `Mapped[...]` columns, `lexis.db.base.Base` with a constraint naming
  convention.
- **Sessions** (`lexis.db.session`): `SessionDep`, one `AsyncSession` per request,
  `expire_on_commit=False`. The dependency **never commits**; it rolls back on any exception and always
  closes, with `Depends(..., scope="function")` so that cleanup runs **before** the response is sent
  (FastAPI 0.168's default `"request"` scope runs it after; verified in its source).
- **Commits are explicit** in the code that changes data (`await session.commit()`).
- **Repositories** (`lexis.db.repository.Repository`): take the session; may `flush()`, never commit.
- **Readiness**: `PostgresCheck` takes the engine and runs `SELECT 1` through the pool.
- **Tests**: `lexis_test` is dropped and recreated once per run on the compose Postgres; each test gets a
  session bound to a connection inside a transaction that's rolled back, with
  `join_transaction_mode="create_savepoint"`.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| SQLAlchemy Core only | More explicit SQL, but rows are tuples and pyright can't check attribute access |
| Raw asyncpg | No unit of work, no migrations integration, hand-written mapping |
| Auto-commit in the dependency after the endpoint | Hidden writes; with the default scope a commit failure happens after the client got 200 |
| `scope="request"` (FastAPI default) | Rollback/close after the response: errors can't affect the response, connections are held longer |
| Repositories that commit | Two repository calls couldn't be one atomic unit |
| Truncate tables between tests | Slower, and leaks when a test crashes mid-way |
| Default `join_transaction_mode` | A `rollback()` in code under test ended the outer test transaction (test proves it) |
| testcontainers | Extra dependency and Podman socket setup; compose already runs in CI (ADR 0012) |

## Consequences

- Every write path ends with an explicit `commit()`; reviews check for it.
- Async sessions can't lazy-load: load relationships explicitly (`selectinload`) when models get them.
- Integration tests need the compose Postgres; the `lexis` user must be able to create databases (it's the
  image's superuser locally and in CI).
- `/ready` exercises the real pool; after a Postgres restart, `pool_pre_ping` replaces dead connections
  (verified: 503 while stopped, 200 again without restarting the app).
- `sslmode` in Fly's URLs (M11) may need translating for asyncpg; checked when deploying.
