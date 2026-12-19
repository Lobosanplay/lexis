# 0003: Testing conventions

- **Status:** accepted
- **Date:** 2026-12-19
- **Issue/PR:** #3

## Context

AGENTS.md §6 requires TDD and ≥ 85% coverage. Every later PR needs the same answers to: where do
tests go, how are they categorised, how do async tests run, and when is coverage enforced?

## Decision

- **Tools**: pytest 9 (native `[tool.pytest]` TOML table), pytest-asyncio, pytest-cov/coverage.py.
- **Layout and markers**: `tests/unit/`, `tests/integration/`, `tests/contract/`. A hook in
  `tests/conftest.py` marks each test by its top-level folder, so `pytest -m unit` works with no
  decorators.
  - `unit`: no external services; must stay fast.
  - `integration`: real Postgres/Redis from compose (from M2).
  - `contract`: public API shape (OpenAPI, error envelope) (from M1).
- **Strictness**: `--strict-markers`, `--strict-config`, and `filterwarnings = ["error"]`
  (every warning fails the run, so deprecations are fixed early).
- **Async**: `asyncio_mode = "auto"`, with function-scoped event loops for tests and fixtures
  (isolation over speed; revisit if DB fixtures need a wider scope).
- **Coverage**: `source = ["lexis"]`, **branch coverage**, `fail_under = 85`. Enforced on full
  runs with `uv run pytest --cov` (CI and before every PR), not on every ad-hoc `pytest` call.
- **"Test the test"**: a new test must be seen failing at least once (red) before it's trusted.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| `asyncio_mode = "strict"` | A decorator on nearly every test in an async-first codebase |
| anyio pytest plugin | Also valid (FastAPI uses anyio); pytest-asyncio was chosen in the issue and is more common in job postings |
| `--cov` in `addopts` (always on) | Running a single test would fail the coverage gate |
| One `conftest.py` per folder to apply markers | Three files doing the same thing; one hook is clearer |
| Line coverage only | Hides untested `else` paths; branch coverage is stricter at no cost |
| `[tool.pytest.ini_options]` | Legacy ini-style table; pytest 9's native table uses real TOML types |

## Consequences

- `pytest -m <marker>` exits with **code 5** when no tests match (e.g. `integration` before M2).
  CI must treat that correctly (issue #5).
- `filterwarnings = ["error"]` can break on a dependency upgrade that adds a deprecation warning.
  Fix it, or add a narrow, commented filter for that one warning.
- Removing pytest-asyncio breaks loudly: `--strict-config` rejects its unknown options, and pytest 9
  fails (doesn't skip) async tests without a plugin.

## Learn more

- [TDD and the test pyramid](../concepts/tdd-and-test-pyramid.md)
