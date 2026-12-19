# 0004: Git hooks with pre-commit, split by stage

- **Status:** accepted
- **Date:** 2026-12-19
- **Issue/PR:** #4

## Context

AGENTS.md §6 requires hooks for lint, format, secret scanning and file hygiene. Hooks run on every
commit, so slow hooks get bypassed. Tool versions must not drift between hooks, `uv.lock` and CI.

## Decision

- **Runner**: `pre-commit` 4.7 in the `dev` group. A single `uv run pre-commit install` sets up all
  three stages (`default_install_hook_types`).
- **Stages**:

| Stage | Hooks |
| --- | --- |
| `pre-commit` (fast) | trailing-whitespace, end-of-file, mixed-line-ending (LF), check-yaml, check-toml, merge-conflict, case-conflict, **check-added-large-files (500 KB)**, detect-private-key, **no-commit-to-branch `main`**, **gitleaks**, ruff check `--fix`, ruff format (Python + Markdown) |
| `commit-msg` | conventional-pre-commit `--strict` with types `feat fix docs test refactor chore ci perf build` |
| `pre-push` | pyright strict, `pytest --cov` (coverage gate) |

- **Single version source**: ruff, pyright and pytest run as `repo: local` hooks via
  `uv run --frozen …`, so they use exactly the `uv.lock` versions. External hook repos
  (pre-commit-hooks v6.0.0, gitleaks v8.30.0, conventional-pre-commit v4.5.0) are pinned by tag
  and updated deliberately with `uv run pre-commit autoupdate`.
- `language: unsupported` for local hooks (the current name of what older pre-commit called `system`).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| prek (Rust reimplementation) | Faster, same config, but less known; can switch later without config changes |
| `astral-sh/ruff-pre-commit` hook repo | Pins ruff a second time, and the two versions drift: "passes locally, fails in CI" |
| pyright + pytest on every commit | Seconds per commit encourages `--no-verify`; pre-push is cheap enough |
| CI-only type/test checks | Slower feedback |
| Pinning hook repos to commit SHAs (`autoupdate --freeze`) | Stronger supply-chain guarantee, less readable; revisit when Dependabot/Renovate is added |
| detect-secrets instead of gitleaks | gitleaks has broader built-in rules and is a single binary |

## Consequences

- Hooks are **not** cloned with the repo: every clone must run `uv run pre-commit install`.
  Local hooks can be skipped (`--no-verify`, which AGENTS.md forbids), so **CI (#5) is the real
  enforcement** and must run the same checks.
- gitleaks is built with Go on first run (Go was already installed; otherwise pre-commit
  downloads a toolchain into its cache).
- Docs must never contain realistic-looking secrets, or gitleaks blocks the commit. Use
  placeholders like `<token>`.
- `check-added-large-files` applies to every file. If a lockfile ever exceeds 500 KB (possible once
  the training group adds torch), add a narrow `exclude`, never raise the limit for everything.
- `no-commit-to-branch` also blocks squash commits made locally on `main`; merges happen on GitHub.
