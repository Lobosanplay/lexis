# 0006: Local backing services with compose (Postgres 18, Redis 8, podman-compose)

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #6

## Context

From M2 the API needs Postgres (data) and Redis (rate limits, arq queue). Every developer and CI
must get the same versions with one command. The dev machine runs rootless Podman on Fedora with
SELinux enforcing; CI runners have Docker.

## Decision

- **`compose.yaml`** (project name `lexis`), run locally with `podman compose`, backed by
  **podman-compose 1.6.0** from Fedora's repos.
- **Images pinned to exact tags**, fully qualified (`docker.io/library/…`, since Podman doesn't assume Docker Hub):
  `postgres:18.7-alpine`, `redis:8.12-alpine`.
- **Security**:
  - ports bound to `127.0.0.1` only (a bare `"5432:5432"` listens on all interfaces);
  - credentials only from `.env` via `${VAR:?message}`, so compose refuses to start without them;
  - Redis requires a password, passed via an env var so it isn't visible in process arguments.
- **Data**: named volumes (`pgdata`, `redisdata`), not bind mounts. Postgres 18 images store data in
  `/var/lib/postgresql/18/docker`, so the volume mounts `/var/lib/postgresql`. Redis uses AOF persistence.
- **Health**: `pg_isready` and authenticated `redis-cli ping` healthchecks; `up --wait` blocks until healthy.
- **Limits**: `mem_limit` 512 MB (Postgres) and 256 MB (Redis).
- **Profiles**: later services (`mlflow` in M3, `observability` in M8) go behind profiles so the
  default `up` stays light.
- **CI**: a `compose` job boots the same file with **Docker Compose** and checks both services respond.
- **Dependabot** `docker-compose` ecosystem (weekly, 7-day cooldown), **ignoring Postgres major
  versions**, because those need a data migration, not an image swap.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| docker-compose v2 + Podman socket | Exact Docker behaviour, but needs an extra binary and a socket service; CI already covers Docker |
| Postgres 19 | Released very recently; drivers and hosts may lag behind |
| Valkey 9 | BSD-licensed fork, same protocol; ADR 0001 chose Redis and job postings ask for Redis. Easy to swap later |
| `latest` / major-only tags (`postgres:18`) | Silent upgrades; versions must change in reviewed PRs |
| Bind mounts (`./data/pg`) | SELinux relabelling (`:Z`) and rootless UID ownership problems on Fedora |
| Non-Alpine (Debian) images | Larger. Alpine's musl libc is fine for these servers (not for our Python image, decided in M1) |
| Testcontainers instead of compose | Decided per test in M2; compose is still needed for running the app locally |

## Consequences

- `cp .env.example .env` is a required setup step (documented in the README and runbook).
- Upgrading Postgres across majors needs a dump/restore procedure (runbook) and a manual PR.
- Two compose implementations (podman-compose locally, Docker in CI) can differ in edge cases;
  the CI job catches Docker-side problems, and Podman quirks get bug records (see bug 0001).
- Ports 5432/6379 must be free locally; override with `LEXIS_POSTGRES_PORT` / `LEXIS_REDIS_PORT`.
