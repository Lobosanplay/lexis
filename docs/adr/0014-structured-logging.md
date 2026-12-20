# 0014: Structured logging with structlog, one pipeline for all loggers

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #24

## Context

Until #24 the only logs were Uvicorn's plain-text lines: not searchable by request, not
machine-readable, and Uvicorn's access log includes raw paths and query strings. M8's log tooling and
everyday debugging need structured, privacy-safe logs correlated by `request_id` (ADR 0013).

## Decision

- **structlog 26.1** for our code; stdlib `logging` records (Uvicorn, asyncpg, …) rendered by the same
  processors via `structlog.stdlib.ProcessorFormatter`, so output is one consistent stream.
- **Processors**: merge contextvars → level → logger name → `%`-args → ISO UTC timestamp → redaction →
  renderer (`JSONRenderer` + `format_exc_info`, or `ConsoleRenderer`).
- **Format**: `LEXIS_LOG_FORMAT` = `json` | `console`; unset means console in development, JSON
  otherwise. Level from `LEXIS_LOG_LEVEL`.
- **Correlation**: `RequestIDMiddleware` clears and binds `request_id` in `structlog.contextvars` per request.
- **Access log**: pure-ASGI `AccessLogMiddleware` (inside RequestID): method, route **template**, status,
  duration. Uvicorn's access log is disabled. Successful probes at DEBUG; status ≥ 500 at WARNING.
- **Crashes**: logged by `AccessLogMiddleware` (inside the request context, so with `request_id`). The
  `uvicorn.error` "Exception in ASGI application" record (no context) is dropped by a filter, so each
  crash is logged once.
- **Privacy**: no bodies, query strings, headers or IPs; key-based redaction as a safety net (suffix
  matching); `httpx`/`httpcore` at WARNING (bug 0002).
- `cache_logger_on_first_use=False`: loggers must pick up reconfiguration (tests).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| stdlib `logging` + a JSON formatter only | Works, but no first-class context binding or processor chain |
| Loguru | Its own global sink model; integrating stdlib libraries and contextvars is less explicit |
| Keep Uvicorn's access log | Raw paths with query strings; plain text; no `request_id` |
| Let Uvicorn log crash tracebacks | Logged outside the request context: no `request_id`, the exact correlation we need |
| Substring redaction (`"token" in key`) | Would hide NLP fields like `token_count` |
| Client IP in access logs | Personal data; Fly's edge logs keep IPs if abuse investigation needs them |

## Consequences

- Process-wide configuration: the last `configure_logging` call wins (tests reconfigure freely).
- The duplicate-traceback filter matches Uvicorn's message text; if Uvicorn changes it, the worst case
  is a second traceback line, not lost information.
- New dependencies that make HTTP calls must be checked for URL logging (bug 0002 prevention).
- M6 workers bind their own context (`job_id`); M8 adds trace IDs alongside `request_id`.
