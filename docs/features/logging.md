# Feature: structured logging and request correlation

- **Milestone / Issue / PR:** M1 / #24 / see devlog 2026-12-20
- **Status:** shipped

## What it does

All output (our code, Uvicorn, libraries) is one stream of structured log lines: JSON in
production, readable coloured lines in development. Every line written during a request carries that
request's `request_id`, the same value the client receives in `X-Request-ID`.

## How it works

- `src/lexis/core/logging.py`: `configure_logging(settings)` (called by `create_app`) sets up structlog
  and routes stdlib `logging` through the same processors (`ProcessorFormatter`).
- `src/lexis/api/request_id.py`: binds `request_id` with `structlog.contextvars` at the start of each request.
- `src/lexis/api/access_log.py`: `AccessLogMiddleware` writes one `request` line per request and logs
  unhandled exceptions (`unhandled_exception`) inside the request context.
- Uvicorn's access log is disabled (replaced); its crash traceback (logged without context) is filtered
  out because ours already has it.

## Contract: log fields

Every line:

| Field | Example | Notes |
| --- | --- | --- |
| `event` | `request` | What happened (snake_case for our events) |
| `level` | `info` | debug / info / warning / error |
| `logger` | `lexis.access` | Module or library name |
| `timestamp` | `2026-12-20T17:30:02.114Z` | ISO 8601, UTC |
| `request_id` | `0146febc…` | Present for anything logged during a request |

`request` (access log) adds:

| Field | Example | Notes |
| --- | --- | --- |
| `method` | `GET` | |
| `route` | `/v1/jobs/{job_id}` | Route **template**; `<unmatched>` for unknown paths |
| `status` | `200` | 500 if the app crashed before responding |
| `duration_ms` | `5.94` | Time inside the app |

`unhandled_exception` adds `exception` (the formatted traceback in JSON mode).

Real production-mode output (with a temporary crashing route):

```json
{"event": "unhandled_exception", "request_id": "0146febc01b04d34b984eabad8df2810", "level": "error", "logger": "lexis.access", "exception": "Traceback (most recent call last): … RuntimeError: kaboom"}
{"method": "GET", "route": "/boom", "status": 500, "duration_ms": 5.94, "event": "request", "request_id": "0146febc01b04d34b984eabad8df2810", "level": "warning", "logger": "lexis.access"}
```

## Rules and limits

- **Never logged**: request/response bodies, query strings, headers (incl. `Authorization`), client IPs,
  raw paths (templates only), and full URLs from httpx/httpcore (bug 0002).
- **Redaction safety net**: keys `password`, `secret`, `token`, `authorization`, `cookie`, `api_key` or
  ending in `_password`, `_secret`, `_token`, `_key` are replaced with `[REDACTED]`. Suffix matching keeps
  NLP fields like `token_count` visible.
- **Levels**: successful `/health` and `/ready` requests are DEBUG (hidden at the default INFO); any
  request with status ≥ 500 is WARNING; crashes are ERROR.
- Configuration is process-wide; the last `configure_logging` call wins.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LEXIS_LOG_LEVEL` | `INFO` | Minimum level for all loggers |
| `LEXIS_LOG_FORMAT` | unset | `json` or `console`; unset = console in development, JSON otherwise |

## How to test it

```bash
uv run pytest tests/unit/test_logging.py
LEXIS_LOG_FORMAT=json uv run uvicorn --factory lexis.main:create_app
curl -s localhost:8000/nope >/dev/null    # → one JSON "request" line, route "<unmatched>"
```

Finding a request: [runbook](../runbooks/investigate-a-request.md).

## Known limitations / future work

- Log shipping and search (Grafana Loki or similar) arrive with observability in M8; trace IDs will
  join `request_id` then.
- Background jobs (M6) must bind their own context (e.g. `job_id`).
