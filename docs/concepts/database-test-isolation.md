# Concept: isolating database tests with transactions and savepoints

- **First used in:** issue #37 · `tests/integration/conftest.py`, ADR 0018

## In one sentence

Run each test inside a transaction that is always rolled back, so tests see a clean database, in any
order, without slow cleanup.

## The problem it solves

Tests that share a database leak rows into each other: a test passes alone and fails after another, or only
in a certain order. Truncating tables after each test is slow and doesn't run if a test crashes halfway.

## How it works

```text
once per run:   DROP/CREATE DATABASE lexis_test, create the schema
per test:       connection.begin()                ← outer transaction (never committed)
                  session (create_savepoint)
                    SAVEPOINT a … code under test … commit() → RELEASE SAVEPOINT a
                    SAVEPOINT b … error → rollback()  → ROLLBACK TO SAVEPOINT b
                transaction.rollback()            ← everything disappears
```

**Savepoints** are transactions inside a transaction. With `join_transaction_mode="create_savepoint"`,
the session's own `commit()` and `rollback()` only affect a savepoint, so code under test can commit and
roll back normally while the outer transaction stays in the test's control.

**Why not the default mode?** SQLAlchemy's default lets the session's `rollback()` roll back the *outer*
transaction. A test whose code handles an error by rolling back then loses its earlier data, and later
statements run outside the test transaction, where they really commit. Lexis has a test for exactly this,
and it fails under the default mode.

**DDL is transactional in Postgres**, so even `CREATE TABLE` inside a test is rolled back.

## How Lexis uses it

- `test_database_url` (session scope) recreates `lexis_test` on its own event loop (`asyncio.run`), because
  asyncpg connections belong to the loop that created them and each test has its own loop.
- `db_session` gives every test a savepoint-mode session on a fresh connection (`NullPool`).
- The isolation test runs twice, inserting the same unique slug and committing each time; it passes in both
  orders only because nothing leaks.

## Pitfalls

- Sharing an async engine across event loops ("attached to a different loop" errors).
- Code that opens its *own* connection (not the test session) sees nothing of the test transaction.
- Testing isolation with one test proves nothing: you need two that would collide.
- Assuming a random-order plugin is installed: Lexis has none, so order is checked explicitly.
- Expecting time to pass inside a test: Postgres's `now()` is the transaction's start time, and the whole
  test is one transaction, so every `now()` returns the same value. Set timestamps explicitly when a test
  depends on them (#41, revoking twice).

## Interview check

- *How do you keep database tests independent?* A transaction per test, rolled back; savepoints so code can
  commit inside it.
- *What's a savepoint?* A named point inside a transaction you can roll back to without ending it.

## Further reading

- SQLAlchemy, joining a session into an external transaction: https://docs.sqlalchemy.org/en/20/orm/session_transaction.html#joining-a-session-into-an-external-transaction-such-as-for-test-suites
- Postgres `SAVEPOINT`: https://www.postgresql.org/docs/current/sql-savepoint.html
