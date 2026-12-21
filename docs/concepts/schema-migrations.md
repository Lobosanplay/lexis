# Concept: schema migrations, drift, and changing a live database

- **First used in:** issue #38 · `src/lexis/migrations/`, `src/lexis/db/migrate.py`, ADR 0019

## In one sentence

A migration is a versioned, reviewed script that moves the database schema from one revision to the next
(and back), so every environment reaches exactly the same schema by the same steps.

## The problem it solves

Code expects certain tables and columns. Without migrations, someone changes a table by hand on one machine;
production, CI and a colleague's laptop silently differ, and the failures show up as runtime errors. You also
lose the history of *why* the schema looks the way it does.

## How it works

```text
versions/0001_create_api_keys.py   upgrade(): CREATE TABLE ...   downgrade(): DROP TABLE ...
versions/0002_add_quota_columns.py down_revision = "0001"
                                        ▲
database: alembic_version = "0001" ─────┘  "upgrade head" runs 0002 and records "0002"
```

- Each migration names its parent (`down_revision`), forming a chain. `head` is the newest.
- The database stores its current revision in the one-row table `alembic_version`.
- `upgrade head` runs every migration after the current one; `downgrade -1` runs one `downgrade()`.
- **Autogenerate** compares the models' metadata with the live database and drafts a migration. It can't see
  intent: a renamed column looks like "drop one, add another". A human reviews every draft.
- **Drift**: models and migrations disagree. `alembic check` detects it; Lexis runs it in CI.
- On Postgres, DDL is transactional: a migration that fails halfway is rolled back entirely.

## Changing a live table without downtime: expand, then contract

During a deploy, old and new code run at the same time against one database. So a schema change must work
with both:

| Step | Example: rename `name` to `label` |
| --- | --- |
| 1. Expand (migration) | Add `label`, nullable; backfill it from `name` |
| 2. Deploy code | Writes both, reads `label` |
| 3. Contract (later migration) | Drop `name` once no running code uses it |

A direct `RENAME COLUMN` would break the old code still serving requests during the rollout.

## How Lexis uses it

- Migrations live inside the package so the production image can run them: `python -m lexis.db.migrate`.
- The app never migrates on startup; `/ready` stays 503 (`SchemaNotAtHeadError`) until someone does.
- Tests build `lexis_test` with the migrations, and test upgrade → downgrade → upgrade, `alembic check`,
  and that every model module is registered (a missing import would make autogenerate drop a table).

## Pitfalls

- Trusting autogenerate blindly (renames, `NOT NULL` columns on full tables, enum changes).
- A `downgrade()` that doesn't undo the `upgrade()`, untested until the day you need it.
- Editing a migration that has already run somewhere: write a new one instead.
- Migrating on app startup with several instances.
- Long locks: adding an index on a big table blocks writes unless created `CONCURRENTLY`.

## Interview check

- *Why not just `create_all()`?* It can create tables but never change existing ones, and keeps no history.
- *How do you rename a column with zero downtime?* Expand, migrate code, contract.
- *How do you know models and migrations match?* Run autogenerate's comparison (`alembic check`) in CI.

## Further reading

- Alembic tutorial: https://alembic.sqlalchemy.org/en/latest/tutorial.html
- Autogenerate, what it can and can't detect: https://alembic.sqlalchemy.org/en/latest/autogenerate.html
- Expand/contract ("parallel change"): https://martinfowler.com/bliki/ParallelChange.html
