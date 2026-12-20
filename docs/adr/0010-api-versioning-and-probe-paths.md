# 0010: URL-path API versioning; probes at the root

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #22

## Context

The public API will be consumed by the web playground (M10) and external clients, so breaking
changes need a migration path. Probes are consumed by infrastructure (compose, Containerfile, Fly).

## Decision

- **Versioning by URL path**: the public API lives under `/v1` (`src/lexis/api/v1.py`). Additive,
  backwards-compatible changes (new endpoints, new optional fields) stay in `v1`. A `/v2` is only
  introduced for breaking changes, and `/v1` is then kept running for a documented deprecation period.
- **Probes at the root**: `GET /health` and `GET /ready` are infrastructure endpoints, outside API
  versioning, so orchestrator configs never change when a new API version ships.
- **Readiness design**: pluggable `ReadinessCheck` protocol, checks registered on `app.state` by
  `create_app(readiness_checks=...)`, run concurrently with a per-check timeout
  (`LEXIS_READY_TIMEOUT_S`, default 2 s), `503` if any fails, error **type** only in responses.
- Probes are unauthenticated.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Header/media-type versioning (`Accept: application/vnd.lexis.v1+json`) | Invisible in URLs and logs, harder to try with curl, poorly supported by generated clients |
| Query parameter (`?version=1`) | Easy to forget; caches and routing handle paths better |
| No versioning | The first breaking change would break every client at once |
| Probes under `/v1` (the original roadmap wording) | Probe URLs would change with every API version |
| One `/health` that checks dependencies | Restart storms when a dependency blips (see the liveness concept page) |
| Sequential checks | Total latency = sum of checks; one slow check stalls the probe |

## Consequences

- Issue #27 updated: the image healthcheck uses `/health`.
- New public endpoints go on `v1.router`, never on the app directly.
- New dependencies add a `ReadinessCheck` (M4: models loaded).
- Probe traffic is frequent; logging (#24) should keep it from drowning real requests.
