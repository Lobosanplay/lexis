# Concept: static typing and linting (ruff + pyright strict)

- **First used in:** issue #2 · `pyproject.toml` (`[tool.ruff]`, `[tool.pyright]`), ADR 0002

## In one sentence

Static analysis reads your code **without running it** and reports bugs, unsafe patterns and
inconsistent style, so mistakes surface in the editor or CI instead of in production.

## The problem it solves

Python only finds many errors at runtime: a typo'd attribute, `None` where a string was expected,
a blocking `time.sleep` inside an async endpoint. Tests catch some of these, but only on the paths
you thought to test.

## How it works

Two tools with different jobs:

| | ruff (linter + formatter) | pyright (type checker) |
| --- | --- | --- |
| Question it answers | "Is this code suspicious, unsafe or messy?" | "Do the types line up everywhere?" |
| Works on | Patterns in syntax (AST) | Inferred and annotated types across files |
| Examples | unused import, `md5`, mutable default, blocking call in `async def`, banned import | `str` has no `.length`, missing annotation, `Optional` not checked |
| Speed | Milliseconds (Rust) | Seconds |

**Strict mode** in pyright means every parameter and return must have a known type, and
`Any`/unknown types may not leak. It's harder at first, but types become documentation that
can't go out of date.

**Formatting** (`ruff format`) removes style debates: one canonical layout, applied automatically.

## How Lexis uses it

Real output from a deliberately bad file used to verify the setup (not committed):

```python
import hashlib
import os
import time

import torch


async def load_key(path):
    time.sleep(1)
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def add_label(label: str, labels: list[str] = []) -> list[str]:
    labels.append(label)
    return labels


def count_chars(text: str) -> int:
    return text.length
```

```text
ruff:
F401     `os` imported but unused
TID251   `torch` is banned: Runtime must not import torch; use ONNX Runtime (AGENTS.md §4).
ASYNC251 Async functions should not call `time.sleep`
S324     Probable use of insecure hash functions in `hashlib`: `md5`
ASYNC230 Async functions should not open files with blocking methods like `open`
B006     Do not use mutable data structures for parameter defaults

pyright (strict):
Type annotation is missing for parameter "path" (reportMissingParameterType)
Cannot access attribute "length" for class "str"
Return type is unknown (reportUnknownVariableType)
```

Note the split: ruff found the **unsafe patterns**, pyright found the **crash** (`text.length`
raises `AttributeError` at runtime; the correct call is `len(text)`). Neither tool alone catches everything.

**The import boundary**: `TID251` turns the AGENTS.md §4 rule into an automatic check, so the
runtime can't accidentally depend on torch.

Daily commands:

```bash
uv run ruff check .          # lint
uv run ruff check --fix .    # apply safe autofixes
uv run ruff format .         # format (use --check in CI)
uv run pyright               # type check
```

## Pitfalls

- Silencing instead of fixing. `# noqa` and `# type: ignore` must name the rule and give a reason:
  `# pyright: ignore[reportUnknownMemberType]  # lib X ships no stubs`.
- `B006` mutable defaults: the default list is created **once** and shared across calls, so state
  leaks between requests.
- Blocking I/O in `async def` freezes the event loop for *every* concurrent request. Use async
  libraries or `anyio.to_thread.run_sync`.
- `--unsafe-fixes` can change behaviour; review them.
- Untyped third-party libraries raise `reportUnknown*` in strict mode (see ADR 0002 consequences).

## Interview check

- *Linter vs type checker?* A linter matches risky patterns; a type checker proves type consistency
  across the program. They overlap little, so use both.
- *Why strict typing in Python?* It catches whole classes of runtime errors early, documents
  interfaces, and makes refactoring safe. It's cheapest to adopt on day one.
- *Why is `time.sleep` in an async endpoint bad?* asyncio is single-threaded cooperative
  multitasking; a blocking call stops the event loop, so all requests stall.

## Further reading

- ruff rules: https://docs.astral.sh/ruff/rules/
- pyright configuration: https://microsoft.github.io/pyright/#/configuration
- Python typing docs: https://typing.python.org/
