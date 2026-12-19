# 0002: Lint rule set, type-checking strictness and import-boundary enforcement

- **Status:** accepted
- **Date:** 2026-12-19
- **Issue/PR:** #2

## Context

ADR 0001 chose ruff and pyright (strict). It did not choose *which* rules apply or how to enforce
the AGENTS.md §4 boundary ("`src/lexis` must never import torch, transformers or `training/`").
A rule that lives only in a document gets broken eventually; a rule enforced by a tool doesn't.

## Decision

**ruff** (`pyproject.toml` → `[tool.ruff]`):

- `target-version = "py313"`, `line-length = 100`.
- Rule groups: `E`, `W`, `F`, `I`, `UP`, `B`, `SIM`, `C4`, `RUF`, `N`, `S`, `ASYNC`, `PT`, `TID`.
  - `S` (bandit) because M2 handles API-key hashing and secrets.
  - `ASYNC` because FastAPI and arq are async; a blocking call there stalls every request.
- `tests/**` may use `assert` (`S101`).
- `ban-relative-imports = "parents"`: no `from ..x import y`; use absolute `lexis.*` imports.
- **Boundary**: `banned-api` makes `torch`, `transformers` and `training` imports a lint error
  (`TID251`) everywhere except `training/**`.
- `ruff format` is the only formatter. Since ruff 0.17 it also formats Python code blocks inside
  Markdown, so code examples in `docs/` are checked too.

**pyright**: `typeCheckingMode = "strict"` on `src/` and `tests/`, Python 3.13, using `.venv`.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| `select = ["ALL"]` | Very noisy (docstring rules on every function, conflicting rules); it teaches you to silence the linter instead of read it |
| Only the defaults (`E`, `F`) | Misses security, async and bugbear issues that matter for this project |
| Line length 88 (Black default) | Type-annotated FastAPI signatures wrap too often |
| pyright `standard` mode | Lets unknown types (`Any`) leak silently; strict from day one is cheaper than retrofitting |
| basedpyright | Stricter fork with no Node dependency; kept pyright as ADR 0001 decided. Revisit if Node causes CI pain |
| import-linter for the boundary | Extra tool; ruff's `banned-api` covers it with zero extra dependencies |

## Consequences

- Third-party libraries without type stubs will produce `reportUnknown*` errors in strict mode.
  Handle them with stubs, typed wrappers, or a narrowly scoped and commented ignore, never by
  turning strictness off globally.
- `docs/` Markdown with Python blocks must contain valid, formatted Python.
- The PyPI `pyright` package needs Node.js; it downloads pyright on first run (cached afterwards).
  CI must allow for that (issue #5).
- `training/` gets its own per-file exemption for `TID251` only; all other rules still apply.

## Learn more

- [Static typing and linting](../concepts/static-typing-and-linting.md)
