# Runbook: create, review, apply and roll back a database migration

## When to use this

- You changed a model in `src/lexis/**/models.py` (or added one).
- `/ready` returns 503 with `"schema": {"status": "error", "error": "SchemaNotAtHeadError"}`.
- `test_models_and_migrations_do_not_drift` or `test_every_model_is_registered_for_autogenerate` failed.

## Before you start

- `podman compose up -d --wait` (Postgres running) and a `.env` (`cp .env.example .env`).
- Migrations change data structures; a downgrade that drops a table **deletes its data**. On a shared or
  production database, take a backup first (runbook for M11).

## Steps

1. **New model module?** Import it in `src/lexis/db/models.py`. Alembic only sees models imported there.

2. **Generate** the migration from the model changes, with the next number as its id:

   ```bash
   uv run alembic revision --autogenerate --rev-id 0002 -m "add quota columns to api_keys"
   ```

   This writes `src/lexis/migrations/versions/0002_add_quota_columns_to_api_keys.py`.

3. **Review it**. Autogenerate is a draft, not a truth:
   - A **rename** appears as drop + add (data loss): replace with `op.alter_column(..., new_column_name=...)`.
   - A new `NOT NULL` column on a table with rows needs a `server_default` or a backfill step.
   - The `downgrade()` must undo exactly what `upgrade()` did.
   - Remove the `# ### commands auto generated` comments, and give the docstring an issue number.
   - See the SQL it will run: `uv run alembic upgrade 0001:0002 --sql`.

4. **Apply** it locally and check:

   ```bash
   uv run python -m lexis.db.migrate upgrade
   uv run alembic check          # "No new upgrade operations detected."
   uv run pytest -m integration  # round-trip, drift, constraints
   ```

5. **Deploy order**: migrate first, then start the new code. With the compose image:

   ```bash
   podman compose --profile app exec -T api python -m lexis.db.migrate upgrade
   ```

## Verify

```bash
uv run python -m lexis.db.migrate current    # → 0002 (head)
curl -s http://127.0.0.1:8000/ready          # → "schema": {"status": "ok", ...}
```

## Roll back

```bash
uv run python -m lexis.db.migrate downgrade -1     # one step; logs "Running downgrade 0002 -> 0001"
uv run python -m lexis.db.migrate downgrade base   # everything (drops all tables and their data)
```

Rolling back the schema usually means rolling back the code too: old code with a newer schema is fine only
if the migration was additive (expand, then contract).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `/ready` 503 `SchemaNotAtHeadError` | Database behind (or ahead of) the code | `python -m lexis.db.migrate upgrade` (or deploy matching code) |
| Autogenerate wants to `drop_table` a table you still use | Its model module isn't imported in `lexis/db/models.py` | Import it there |
| `KeyError: 'rev'` from `alembic` | A `%` in `[tool.alembic]` not doubled | Write `%%(rev)s`: Alembic applies `%`-substitution to those values |
| `alembic check` reports a type change you didn't make | Model and migration disagree (e.g. `String(16)` vs `String(24)`) | Write a migration, or fix the model |
| `asyncio.run() cannot be called from a running event loop` | `command.upgrade` called inside async code (`env.py` starts its own loop) | Call it from sync code or `asyncio.to_thread` |

## Related

- [ADR 0019: Schema migrations](../adr/0019-schema-migrations.md)
- [Concept: schema migrations](../concepts/schema-migrations.md)
- [ADR 0018: Data access](../adr/0018-data-access-design.md)
