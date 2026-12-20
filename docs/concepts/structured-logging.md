# Concept: structured logging (structlog, processors, stdlib integration)

- **First used in:** issue #24 · `src/lexis/core/logging.py`, `src/lexis/api/access_log.py`, ADR 0014

## In one sentence

Log *events with fields* (`{"event": "request", "status": 500, "request_id": "…"}`), not sentences,
so machines can filter, count and join them, and route every library's logs through the same pipeline.

## The problem it solves

- `"GET /v1/jobs/8f2c 500 in 41ms"` must be parsed with regexes to answer "how many 500s on this route?".
  A JSON line answers it with `jq 'select(.status >= 500) | .route'`.
- Mixed formats (our JSON + Uvicorn text + library text) break log tooling.
- Logs are a classic leak: bodies, query strings, tokens, personal data.

## How it works

**structlog** turns each log call into a dict (the *event dict*) and passes it through a list of
**processors**, small functions `(logger, method_name, event_dict) -> event_dict`. The last one renders it.

```text
log.info("request", status=200)
  → merge_contextvars      adds request_id bound for this request
  → add_log_level          level: "info"
  → add_logger_name        logger: "lexis.access"
  → TimeStamper            timestamp: ISO UTC
  → redact_sensitive_keys  password/…_token → "[REDACTED]"
  → JSONRenderer           one line of JSON (ConsoleRenderer in development)
```

**Stdlib integration.** Uvicorn, asyncpg and httpx use Python's `logging`. `ProcessorFormatter` is a
stdlib `Formatter` that runs the same processors on their records (`foreign_pre_chain`), so the root
handler emits one consistent stream.

**Levels** are a filter, set once at the root (`LEXIS_LOG_LEVEL`). Choosing the level of each event is a
design decision: successful probes are DEBUG (noise), 5xx are WARNING, crashes ERROR.

## How Lexis uses it

Real JSON-mode run (temporary crashing route, 2026-12-20): 8 lines, **0 non-JSON**, exactly one
traceback, carrying the same `request_id` as the response header; a `?api_key=` query string appeared
nowhere.

## Pitfalls

- **Configuring the root logger changes what every library logs.** Setting it to INFO made httpx log full
  URLs with query strings ([bug 0002](../bugs/0002-httpx-logs-full-urls-with-query-strings.md)). Test the
  *whole* output, not only your own events.
- **Raw paths are data.** `/v1/jobs/8f2c…` contains an ID; log the route template. That also keeps
  metric label cardinality low (M8).
- **Substring redaction** (`"token" in key`) hides NLP fields like `token_count`; match whole keys or suffixes.
- **Configuration is global.** structlog and the root logger are process-wide; with
  `cache_logger_on_first_use=True`, loggers created earlier keep an old pipeline.
- Redaction is a safety net, not a licence to log secrets: never pass request text to a logger.

## Interview check

- *Why structured logs?* Queryable fields, consistent format for tooling, easy correlation by ID.
- *What should an access log contain?* Method, route template, status, duration, correlation ID; not
  bodies, query strings, auth headers.
- *How do you make third-party logs consistent?* Route stdlib logging through the same formatter/processors.

## Further reading

- structlog docs: https://www.structlog.org/en/stable/
- structlog + stdlib: https://www.structlog.org/en/stable/standard-library.html
- OWASP Logging Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html
