# 0007: The test `db_session` expired objects on commit; the app's sessions don't

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-21 · **Date fixed:** 2026-12-21
- **Severity:** medium (tests and production behaved differently; correct code failed only in tests)
- **Area:** tests (database fixtures)
- **Issue/PR:** #40 (fixture from #37)
- **Resolution:** fixed
- **Fix commit:** see PR for #40

## Symptom

Every authenticated request in `test_auth.py` failed with:

```text
sqlalchemy.exc.MissingGreenlet: greenlet_spawn has not been called; can't call await_() here.
Was IO attempted in an unexpected place?
```

The same code served `/v1/me` fine on a real server.

## How to reproduce

Remove `expire_on_commit=False` from the `AsyncSession(...)` in `tests/integration/conftest.py::db_session`
and run `uv run pytest tests/integration/test_auth.py`.

## Root cause

`get_principal` commits (for `last_used_at`) and then reads attributes of the row it loaded. The app's
sessionmaker uses `expire_on_commit=False` (ADR 0018), so those attributes stay loaded. The test fixture
built its own `AsyncSession` (it must bind to the test transaction) and left SQLAlchemy's default `True`.
After the commit the attributes were expired, and reading one triggered an implicit reload, which async
sessions can't do without an explicit `await`.

## Fix

`expire_on_commit=False` in the fixture, matching `lexis.db.session.make_sessionmaker`.

## Regression test

`tests/integration/test_database.py::test_the_test_session_is_configured_like_the_apps` compares the
fixture's `expire_on_commit` with `app.state.sessionmaker.kw`. Removing the option fails it (and every
authenticated test).

## Prevention

- A fixture that rebuilds a production object must copy its behaviour-changing options, with a test
  tying them together.

## Lessons / concepts

- [Database test isolation](../concepts/database-test-isolation.md)
- [ORMs and async sessions](../concepts/orm-and-async-sessions.md): why async sessions can't lazy-load.
