# 0002: httpx logs every request's full URL (including query strings) at INFO

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-20 · **Date fixed:** 2026-12-20
- **Severity:** medium (privacy: secrets in URLs would reach logs)
- **Area:** infra (logging)
- **Issue/PR:** #24
- **Resolution:** fixed
- **Fix commit:** see PR for #24

## Symptom

Two privacy tests failed after routing all stdlib logging through structlog:

```text
AssertionError: assert 'query-secret-456' not in '…'
  'query-secret-456' is contained here:
    cho?token=query-secret-456 \"HTTP/1.1 200 OK\"", "request_id": "ca41…", "level": "info", "logger": "httpx", …
```

and `user-data-here` from the raw path `/nope/user-data-here` appeared the same way.

## How to reproduce

With the logging pipeline from #24 but no httpx override, run
`uv run pytest tests/unit/test_logging.py -k "never_logged or unmatched"`. Any `httpx.AsyncClient`
request then emits `HTTP Request: GET http://…?token=… "HTTP/1.1 200 OK"` at INFO.

## Root cause

httpx logs each request in `httpx/_client.py` (`'HTTP Request: %s %s "%s %d %s"'`) on the stdlib logger
`httpx` at **INFO**, with the full URL including the query string. Before #24 nothing configured the root
logger, so these records were dropped by Python's default (WARNING via `lastResort`). Configuring the root
logger at INFO for our own logs made every library's INFO records visible. Our access log was clean; the
leak came from a dependency's logger.

In tests the caller was the test client. In production it would be any outgoing call Lexis makes (e.g.
M6 webhooks, whose URLs often carry tokens).

## Fix

`configure_logging` sets the `httpx` and `httpcore` loggers to **WARNING** (`_URL_LOGGING_LIBRARIES` in
`src/lexis/core/logging.py`), so their errors are still logged but routine request URLs never are.

Rejected: a processor that strips URLs from every message (fragile string matching); disabling the
loggers entirely (we'd lose real connection errors).

## Regression test

`tests/unit/test_logging.py::test_bodies_query_strings_and_auth_headers_are_never_logged` and
`::test_unmatched_routes_are_logged_without_the_raw_path`. Removing the override makes both fail (red
check 6 in the #24 PR).

## Prevention

- Privacy tests assert on the **entire** captured log output, not just our own events. That's how this
  was found.
- When adding a dependency that makes network calls, check what its loggers emit at INFO/DEBUG and add it
  to `_URL_LOGGING_LIBRARIES` if needed (noted in ADR 0014).

## Lessons / concepts

- [Structured logging](../concepts/structured-logging.md): configuring the root logger changes what
  *every* library logs.
