# 0012: Integration tests run in CI against compose services

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #22
- **Amends:** ADR 0003 (where integration tests run) and ADR 0004 (pre-push pytest hook)

## Context

#22 adds the first integration tests (real Postgres and Redis). Without services, the success paths
of the real checks can't be covered, and ADR 0003 noted that `pytest -m integration` exited with code 5
while no integration tests existed.

## Decision

- The CI **`test` job** copies `.env.example` to `.env`, runs `docker compose up -d --wait` with the
  same `compose.yaml` as local development, runs the **full** suite with the coverage gate, prints
  service logs on failure and tears down with `down -v`.
- `tests/integration/conftest.py` overrides the `settings` fixture to read the repo-root `.env` (the
  root `isolated_env` fixture still clears `LEXIS_*` and the cwd for everything else). Missing `.env`
  fails loudly with setup instructions; integration tests never silently skip.
- The local **pre-push hook** runs `pytest -m "not integration"` without the coverage gate, so pushing
  doesn't require running containers. CI enforces both.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Integration tests only in the `compose` job | Two coverage reports to merge, or the real-service paths never counted |
| GitHub Actions `services:` containers | Duplicates image tags outside `compose.yaml`, and Dependabot's compose updates wouldn't cover them |
| Testcontainers | Another dependency and a second way to start services; compose already exists |
| Skip integration tests when services are down | A skipped test looks green; it can hide a broken setup indefinitely |

## Consequences

- The `test` job takes about 20 s longer (service boot).
- Locally, `uv run pytest --cov` needs `podman compose up -d --wait` first; the CI runbook says so.
- The exit-code-5 caveat from ADR 0003 no longer applies (integration tests exist).
