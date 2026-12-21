# 0006: Coverage reported code after a database `await` as never executed

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-21 · **Date fixed:** 2026-12-21
- **Severity:** low (a wrong metric; it could hide untested code or fail the gate on tested code)
- **Area:** tests (coverage configuration)
- **Issue/PR:** #40
- **Resolution:** fixed
- **Fix commit:** see PR for #40

## Symptom

Every test passed, including `/v1/me` returning 200, which runs all of `get_principal`. Yet:

```text
src/lexis/auth/dependencies.py      46     12     12      0    66%   68-81, 84-86
```

Lines 68 onward are everything after `stored = await ApiKeyRepository(session).by_public_id(...)`.

## How to reproduce

Remove `concurrency = ["greenlet", "thread"]` from `[tool.coverage.run]` in `pyproject.toml` and run
`uv run pytest --cov`.

## Root cause

SQLAlchemy's asyncio extension runs the ORM's synchronous code inside greenlets and switches between them
around database I/O. coverage.py follows one execution context per thread by default. After a greenlet
switch it no longer recorded the coroutine's lines, so they counted as missed. Earlier code happened not
to have logic after an ORM `await` that only integration tests reach, so totals stayed at 100%.

## Fix

`concurrency = ["greenlet", "thread"]` in `[tool.coverage.run]` (coverage 7.18; greenlet is already a
dependency of SQLAlchemy's asyncio support). Coverage went from 97.73% to the true 100%.

## Regression test

None as a test: the coverage report itself is the check, and the gate (`fail_under`) would fail if lines
went missing again. The `pyproject.toml` comment points here.

## Prevention

- When coverage disagrees with what the tests demonstrably run, suspect the measurement first.
- Any library that switches execution contexts (greenlet, gevent, eventlet) needs coverage's
  `concurrency` setting.

## Lessons / concepts

- [TDD and the test pyramid](../concepts/tdd-and-test-pyramid.md): coverage measures what the tracer saw,
  not what ran.
- coverage docs, `concurrency`: https://coverage.readthedocs.io/en/latest/config.html#run-concurrency
