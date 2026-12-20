# Runbook: a CI check failed

Every CI job can be reproduced locally with the same tool versions (they come from `uv.lock`).
Start from an up-to-date branch with `uv sync --locked`.

## 1. Find what failed

```bash
gh pr checks <PR#>                       # which job failed
gh run view <run-id> --log-failed        # only the failing steps' logs
```

Read the **first** error, not the last line ("Process completed with exit code 1" just means a step failed).

## 2. Reproduce by job

| Check | Reproduce locally | Typical causes and fixes |
| --- | --- | --- |
| `lint (pre-commit)` | `SKIP=no-commit-to-branch uv run pre-commit run --all-files --show-diff-on-failure` | `files were modified by this hook`: a fixer changed something. Run it locally, review, commit the fix. zizmor finding: fix the workflow, don't suppress it |
| `typecheck (pyright)` | `uv run pyright` | Missing annotations, unknown types from untyped libraries (see ADR 0002) |
| `test (pytest + coverage)` | `podman compose up -d --wait && uv run pytest --cov` (the job runs integration tests against compose, ADR 0012) | Failing test, or `Required test coverage of 85.0% not reached`: add tests for the lines listed under `Missing`. Integration failures: check the job's "Service logs on failure" step |
| `image (build, smoke, scan)` | `podman compose --profile app up -d --wait --build && scripts/smoke-image.sh podman`; scan: see [build and run the image](build-and-run-the-image.md) | Build error (lockfile, missing file in the build context: check `.dockerignore`); a smoke check `FAIL …` line names the rule broken; trivy gate: a fixable HIGH/CRITICAL, so bump the package or base image (runbook) |
| `secrets (gitleaks, full history)` | `gitleaks git --redact --verbose .` (v8.30.0) | A secret in **any** commit. **Rotate it first**, then see the pre-commit concept page; record it in `docs/bugs/` |
| `conventional PR title` | Check the title against `type: lowercase subject` | `gh pr edit <PR#> --title "feat: …"`; the check re-runs automatically on edit |

## 3. If it passes locally but fails in CI

1. `uv sync --locked` fails → `uv.lock` is stale: run `uv lock`, commit it.
2. Different tool version → make sure you ran through `uv run` (not a globally installed tool).
3. Missing file → it's untracked or gitignored locally (`git status --ignored`).
4. Cache issue (rare) → re-run the job; if still failing, delete the cache under Actions → Caches.
5. Environment (OS, timezone, network) → note it in a `docs/bugs/` record.

## 4. Pushing workflow changes is rejected

`refusing to allow an OAuth App to create or update workflow … without workflow scope`:

```bash
gh auth refresh -h github.com -s workflow
```

## 5. Never

- Never use `--no-verify` or edit a workflow to make a failing check pass. The only sanctioned
  exception is proving CI can fail, on a throwaway draft PR (ADR 0005).
- Never re-run until green without understanding a flaky failure. Record flakiness as a bug.
