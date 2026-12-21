# Feature: health (liveness) and readiness probes

- **Milestone / Issue / PR:** M1 / #22 / see devlog 2026-12-20
- **Status:** shipped

## What it does

Two unauthenticated endpoints that orchestrators (compose, Docker, Fly.io) and humans use to ask:
*is the process alive?* (`/health`) and *can it serve traffic right now?* (`/ready`).

## How it works

```mermaid
flowchart LR
    P[probe] -->|GET /health| H[probes.health] --> U[uptime from app.state.started_at]
    P -->|GET /ready| R[probes.ready] --> RC[readiness.run_checks]
    RC -->|concurrently, each with timeout| PG[PostgresCheck: SELECT 1]
    RC --> RD[RedisCheck: PING]
```

- `src/lexis/api/probes.py`: routes and response models.
- `src/lexis/core/readiness.py`: `ReadinessCheck` protocol and `run_checks` (concurrent, per-check
  `asyncio.timeout`, never raises, reports exception **type** only).
- `src/lexis/core/checks.py`: `PostgresCheck` (asyncpg, short-lived connection, always released) and
  `RedisCheck` (redis-py `PING`).
- `src/lexis/main.py`: `create_app(settings, readiness_checks=None)` registers the checks
  (default: Postgres, schema at the migration head, and Redis, from `Settings`).
- `SchemaCheck` (issue #38, ADR 0019): reads `alembic_version`; fails with `SchemaNotAtHeadError` when the
  database isn't at the head revision this code ships with (never migrated, behind, or ahead).

## Contract

`GET /health` → always `200` while the process runs:

```json
{"status": "ok", "version": "0.1.0", "uptime_s": 3.708}
```

`GET /ready` → `200` when every check passes:

```json
{"status": "ready", "checks": {
  "postgres": {"status": "ok", "latency_ms": 4.5, "error": null},
  "schema": {"status": "ok", "latency_ms": 5.8, "error": null},
  "redis": {"status": "ok", "latency_ms": 5.3, "error": null}}}
```

`503` when any check fails (real output with Redis stopped):

```json
{"status": "not_ready", "checks": {
  "postgres": {"status": "ok", "latency_ms": 12.5, "error": null},
  "redis": {"status": "error", "latency_ms": 0.7, "error": "ConnectionError"}}}
```

`503` one migration behind (real output after `python -m lexis.db.migrate downgrade -1`; `upgrade`
brings it back to `200` without restarting the app):

```json
{"status": "not_ready", "checks": {
  "postgres": {"status": "ok", "latency_ms": 2.2, "error": null},
  "schema": {"status": "error", "latency_ms": 2.2, "error": "SchemaNotAtHeadError"},
  "redis": {"status": "ok", "latency_ms": 2.2, "error": null}}}
```

`error` is the exception class name (`ConnectionError`, `TimeoutError`, `ConnectionRefusedError`…).

## Rules and limits

- `/health` **never** touches dependencies, so a database outage doesn't trigger container restarts.
- `/ready` checks run **concurrently**; each is limited by `LEXIS_READY_TIMEOUT_S`, so the worst case is
  about one timeout, not their sum.
- **Privacy**: responses never include exception messages, hosts, users or connection strings (tested).
- Unauthenticated by design (orchestrators can't send API keys). They reveal only version, uptime and
  dependency names.
- Probes live at the **root**, not under `/v1` (ADR 0010).

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_READY_TIMEOUT_S` | `2.0` | Per-check timeout in seconds (0 < x ≤ 30) |
| Postgres/Redis variables | see `.env.example` | Where the checks connect |

## How to test it

```bash
uv run pytest tests/unit/test_probes.py                 # fake checks, no services needed
podman compose up -d --wait && uv run pytest -m integration   # real Postgres + Redis
uv run uvicorn --factory lexis.main:create_app &
curl -i http://127.0.0.1:8000/health
curl -i http://127.0.0.1:8000/ready
podman stop lexis_redis_1 && curl -i http://127.0.0.1:8000/ready   # → 503, /health still 200
```

## Known limitations / future work

- Each probe opens a new Postgres/Redis connection. M2 switches to the app's connection pool.
- No "models loaded" check yet (M4 adds one).
- Probe requests will show up in access logs; #24 may sample or exclude them.
