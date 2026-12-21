# 0019: Schema migrations: Alembic inside the package, applied explicitly, checked by `/ready`

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #38

## Context

M2 adds the first real tables (`api_keys`, `usage_events`). ADR 0001 chose Alembic. The schema must change
only through reviewed, reversible migrations, and they must run the same way locally, in CI and on Fly.io
(M11), where a release step runs them **from the production image**. That image holds only the installed
package in `/opt/venv` (ADR 0017): no repo checkout, no `alembic.ini`, no top-level `migrations/` folder.

## Decision

- **Location:** `src/lexis/migrations/` (`env.py`, `script.py.mako`, `versions/`), referenced as the package
  resource `lexis:migrations`, so the wheel and the image carry them (checked by listing the wheel and by
  the image smoke test).
- **Applying:** `python -m lexis.db.migrate upgrade|downgrade <rev>|current`. It builds the Alembic config
  in code (no ini file), takes the URL from `Settings` (normalised by `lexis.db.engine`), logs each step
  through the Lexis logging pipeline to stderr, and prints `current` to stdout.
- **Writing:** the plain `alembic` CLI, configured in `[tool.alembic]` in `pyproject.toml` (Alembic ≥ 1.16),
  with readable file names (`0001_create_…py`, `--rev-id`). `env.py` reads the URL from `Settings`, never a
  file. Templates are linted and typed like other code.
- **Never on startup:** the app doesn't migrate itself. Several instances starting together would race, and
  a slow migration would hold startup past health-check deadlines. Instead `SchemaCheck` makes `/ready`
  return 503 (`SchemaNotAtHeadError`) until the database is at the head revision the code ships with.
- **Model registry:** `lexis.db.models` imports every model module; `env.py` and autogenerate use its
  `metadata`. A test in a fresh interpreter fails if any `lexis` module defines a table that registry
  doesn't see (otherwise autogenerate would emit a `DROP TABLE`).
- **Schema (0001):** internal `bigint` identity keys; clients see a random `public_id`. Keys are revoked,
  not deleted; `usage_events.api_key_id` is `ON DELETE RESTRICT`. `CHECK (texts >= 0)`; index on
  `(api_key_id, occurred_at)` for monthly usage. Quota columns arrive with #43 as a second migration.
- **Tests:** `lexis_test` is built by the migrations (not `create_all`), and the integration `settings`
  fixture points at it, so tests never touch the development database. Migration tests use a scratch
  database: upgrade → downgrade to base → upgrade, `alembic check` (no drift, through the real `env.py`),
  constraints, the readiness check and the CLI. They run in the existing CI `test` job.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Top-level `migrations/` + `alembic.ini` (Alembic's default layout) | Not in the wheel or the image: the Fly release step couldn't run them |
| Migrate on app startup | Races between instances; slow migrations block startup; every instance needs DDL rights |
| `create_all` for tests | Tests would pass on a schema production never gets |
| UUIDv7 primary keys | Twice the size of `bigint`; the public identifier is a separate random `public_id` anyway |
| Every M2 column now | Guesses #42/#43 details; a second migration also exercises changing a live table |
| A separate CI `migrations` job | An 8th required check and a ruleset edit for tests that fit the `test` job |
| `compare_metadata` in the drift test | Bypasses `env.py`; `alembic check` tests the configuration developers actually use |

## Consequences

- Every deploy runs `python -m lexis.db.migrate upgrade` before (or as) the release; until then `/ready` is 503
  and traffic isn't routed to the new version. Runbook: `docs/runbooks/database-migrations.md`.
- Migrations must stay compatible with the previous code version during a rolling deploy (expand, then
  contract; see `docs/concepts/schema-migrations.md`).
- The image needs Alembic and Mako at runtime (small; both pure Python).
- Postgres runs each migration in a transaction (transactional DDL): a failing migration leaves no partial
  schema. `CREATE INDEX CONCURRENTLY` can't run in one; such migrations will need an autocommit block.
