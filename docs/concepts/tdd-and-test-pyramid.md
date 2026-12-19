# Concept: TDD, the test pyramid, async tests and coverage

- **First used in:** issue #3 · `tests/`, `pyproject.toml` (`[tool.pytest]`, `[tool.coverage]`), ADR 0003

## In one sentence

Write a failing test that describes the behaviour you want, make it pass with the simplest code,
then clean up. Most tests should be small and fast, a few broad and slow.

## The problem it solves

Tests written *after* the code tend to test what the code does, not what it *should* do, and
they're often never seen failing, so you don't know whether they can catch anything. Without a
structure, suites get slow and flaky, and people stop running them.

## How it works

**The TDD cycle: red → green → refactor**

1. **Red**: write a test for the next small behaviour. Run it and watch it fail *for the right reason*.
2. **Green**: write the minimum code to pass.
3. **Refactor**: improve names and structure while the tests stay green.

**The test pyramid** (in Lexis's folders):

```text
        /contract\      few  – public API shape (OpenAPI, error envelope)
      /integration \    some – real Postgres/Redis via compose
     /    unit      \   many – pure logic, milliseconds, no I/O
```

**pytest essentials**

- Any `test_*` function in a `test_*.py` file is a test, and plain `assert` gives rich failure diffs.
- **Fixtures** are setup code that pytest injects by parameter name (`def test_x(db_session): …`),
  defined in `conftest.py`.
- **Markers** are labels used to select tests (`pytest -m unit`). Lexis applies them by folder.
- **Async tests**: pytest can't run `async def` by itself. pytest-asyncio (mode `auto`) runs each one
  on an event loop.

**Coverage**: the share of code executed by tests.

- *Line* coverage asks "did this line run?"
- *Branch* coverage asks "did both outcomes of each `if` run?" Lexis uses branch coverage.
- Coverage shows what is **untested**; high coverage does **not** prove the tests are good.

## How Lexis uses it

The first three tests, each seen red before being trusted:

| Test | Protects | How it was made to fail (red) |
| --- | --- | --- |
| `tests/unit/test_version.py` | `__version__` comes from package metadata | Hard-coded `"9.9.9"` → `AssertionError: assert '9.9.9' == '0.1.0'` |
| `tests/unit/test_import_boundary.py` | Runtime never loads torch/transformers, even through a dependency (ruff can't see that) | Added `importlib.metadata` to the banned list → it listed every leaked submodule |
| `tests/unit/test_async_setup.py` | pytest-asyncio is wired correctly | Ran with `-p no:asyncio` → `--strict-config` failed first (`Unknown config option: asyncio_default_fixture_loop_scope`); with that relaxed, pytest 9 **failed** the test ("async def functions are not natively supported") |

The coverage gate was proven by adding an untested module: `FAIL Required test coverage of 85.0%
not reached. Total coverage: 16.67%`, with pytest exit code `1`.

Commands:

```bash
uv run pytest                 # all tests (no coverage), quick feedback
uv run pytest --cov           # full run with coverage gate, run before every PR
uv run pytest -m unit         # only unit tests
uv run pytest -x -k version   # stop at first failure; only tests matching "version"
```

pytest exit codes worth knowing: `0` passed · `1` tests failed **or coverage gate failed** ·
`2` interrupted/usage error · `5` **no tests collected** (e.g. `-m integration` before M2).

## Pitfalls

- Never seeing a test fail: it might pass no matter what (wrong assertion, test never runs).
- Chasing 100% coverage with assertion-free tests. Coverage measures execution, not verification.
- Testing implementation details (private functions, exact call order) instead of behaviour, which
  breaks on every refactor.
- Shared mutable state between tests: each test must set up what it needs (fixtures).
- In older pytest, async tests without a plugin were **skipped with a warning**, so they looked
  green but never ran. pytest 9 fails them, and `filterwarnings = ["error"]` guards the rest.

## Interview check

- *What does "red" prove in TDD?* That the test can detect the missing or broken behaviour, i.e. it isn't vacuous.
- *Unit vs integration test?* A unit test checks logic in isolation, fast and without I/O; an
  integration test checks components together with real dependencies (DB, Redis).
- *Is 100% coverage enough?* No. It says every line ran, not that the results were checked. Mutation
  testing or good assertions answer the second question.
- *Line vs branch coverage?* Branch also requires each decision's true and false paths to run.

## Further reading

- pytest docs: https://docs.pytest.org/
- pytest-asyncio: https://pytest-asyncio.readthedocs.io/
- coverage.py branch measurement: https://coverage.readthedocs.io/en/latest/branch.html
- Martin Fowler, "Test Pyramid": https://martinfowler.com/bliki/TestPyramid.html
