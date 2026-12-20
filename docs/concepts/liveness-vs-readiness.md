# Concept: liveness vs readiness probes

- **First used in:** issue #22 · `src/lexis/api/probes.py`, `docs/features/health-and-readiness.md`, ADR 0010

## In one sentence

Liveness asks "should this process be restarted?"; readiness asks "should traffic be sent to it
right now?". They need different answers, so they're different endpoints.

## The problem it solves

Platforms (Kubernetes, Fly.io, Docker, load balancers) act on probe results automatically:

| Probe fails | Platform does |
| --- | --- |
| **Liveness** | kills and **restarts** the container |
| **Readiness** | **stops routing** requests to it (no restart) until it passes again |

If liveness checked the database, a 30-second database blip would make the platform restart *every*
API instance at once. That doesn't fix the database, and it turns a blip into a full outage with
cold starts (a "restart storm").

## How it works

- **Liveness** must depend only on the process itself: can it run its event loop and answer? Fast,
  no I/O.
- **Readiness** checks what a real request needs: database, cache, loaded models. It fails during
  startup (models loading), during dependency outages, and while draining for shutdown.
- **Timeouts**: a probe that hangs is worse than one that fails. Each check gets its own timeout and
  checks run concurrently, so the probe answers in about one timeout at worst.
- **Don't leak**: probes are usually unauthenticated, so they must not return error messages that
  contain hosts, users or connection strings.

## How Lexis uses it

Real run (2026-12-20) with Redis stopped mid-way:

```text
all up        /health 200   /ready 200 {"postgres": ok 7.4 ms, "redis": ok 2.0 ms}
redis stopped /health 200   /ready 503 {"redis": "error", "error": "ConnectionError"}
redis back    /ready 200 (recovered without restarting the API)
```

Breaks the tests caught: sequential checks, no timeout (the probe hung **30 s** instead of 0.2 s),
error messages returned (they contained `('127.0.0.1', 1)`, i.e. the host), 503 not set, `/health`
checking dependencies, and the Postgres connection not released on failure.

## Pitfalls

- Checking dependencies in liveness (the restart storm above).
- No timeout: a hung dependency makes the probe hang, and the platform marks it failed anyway, but slower.
- Doing heavy work in probes (they're called every few seconds by every instance).
- Readiness that checks *optional* dependencies: if Lexis can serve without X, X shouldn't make it not-ready.
- Returning `str(exc)` in responses (leaks infrastructure details).

## Interview check

- *Liveness vs readiness?* Liveness failing → restart; readiness failing → remove from load balancing.
  Liveness must not depend on external services.
- *Why time out each check separately and run them concurrently?* So one slow dependency can't stall
  the whole probe, and total latency is bounded by the slowest single timeout.
- *What about startup?* Kubernetes also has a *startup* probe; in general, readiness stays false until
  initialisation (e.g. model loading) finishes.

## Further reading

- Kubernetes probes: https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/
- Fly.io health checks: https://fly.io/docs/reference/configuration/#services-http_checks
