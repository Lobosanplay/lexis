# 0005: CI design (GitHub Actions)

- **Status:** accepted
- **Date:** 2026-12-19
- **Issue/PR:** #5 / #14
- **Amends:** ADR 0004 (adds the `zizmor` hook)

## Context

Local hooks (ADR 0004) can be skipped or never installed. CI is the enforcement that can't be
bypassed, and in #8 its checks become required for merging into `main`. CI is also an attack
surface: workflows run third-party code with access to the repo.

## Decision

**Workflows**

- `ci.yml` runs on `pull_request`, pushes to `main` and manual dispatch, with four parallel jobs:
  - `lint (pre-commit)`: reuses `.pre-commit-config.yaml` (one source of truth) with
    `SKIP=no-commit-to-branch`, because that hook checks the *checked-out branch* and would fail on
    every push to `main`. Branch protection (#8) does that job on GitHub.
  - `typecheck (pyright)`.
  - `test (pytest + coverage)`: full suite, so pytest exit code 5 can't occur. The coverage table
    goes to the job summary.
  - `secrets (gitleaks, full history)`: `fetch-depth: 0` + `gitleaks git`. The pre-commit hook only
    sees current files; history scanning catches a secret that was added and then deleted.
- `pr-title.yml`: Conventional Commit check on the PR title (types match the local hook; subject
  must not start uppercase). With squash merges **the PR title becomes the commit on `main`**.

**Hardening**

- `permissions: contents: read` (CI) / `pull-requests: read` (title), and `persist-credentials: false`.
- Every action pinned to a **full commit SHA** with a version comment.
- gitleaks CLI v8.30.0 downloaded and verified against a **pinned SHA-256** in the workflow.
- `concurrency` cancels superseded runs. Every job has a `timeout-minutes`.
- **zizmor** (workflow security linter) added as a pre-commit hook, so workflow changes are audited
  locally and in the lint job.
- **Dependabot** weekly for `github-actions` and `uv`, with a **7-day cooldown** (zizmor finding)
  and Conventional Commit prefixes (`ci:`, `build:`).

**Runtime**: `ubuntu-latest`, uv 0.13.10 pinned, Python from `.python-version` (3.13 only), uv and
Python caches enabled, pre-commit environments cached by config hash.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| `gitleaks/gitleaks-action` | Not MIT since v2; contacts a third-party license-validation service; the CLI does the same job |
| Version-tag pins (`@v7`) | Tags can be moved to malicious code (2025 tj-actions incident); SHAs can't |
| One big job | Slower feedback and a single opaque status check |
| Scan only the PR's commit range | Full history takes ~5 s on this repo and is strictly stronger; revisit if the repo grows large |
| Python 3.13 + 3.14 matrix | Production is 3.13; revisit before upgrading |
| Ruff/pyright via dedicated actions | Would pin tool versions twice; `uv run --frozen` uses `uv.lock` |

## Consequences

- Pushing workflow changes needs a token with the `workflow` scope (granted to `gh` on 2026-12-19).
- Dependabot PRs must pass the same checks; their titles already satisfy the title check.
- The `lint` job is the slowest (~50 s cold) because it builds gitleaks with Go; the cache makes later runs faster.
- Required status checks (#8) must use these exact job names; renaming a job means updating the ruleset.
- Proving CI can fail needed a one-time `--no-verify` push on a throwaway draft PR (#15, closed).
  That is the only sanctioned exception to AGENTS.md §6, and it must be recorded whenever it's repeated.

## Learn more

- [Continuous integration](../concepts/continuous-integration.md) · [CI failures runbook](../runbooks/ci-failures.md)
