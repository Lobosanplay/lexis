# Concept: request correlation with contextvars

- **First used in:** issue #24 · `src/lexis/api/request_id.py`, ADR 0014

## In one sentence

`contextvars` give each asyncio task its own copy of "ambient" values, so a request ID bound once at
the edge appears in every log line of that request, at any depth, without passing it as an argument.

## The problem it solves

One server handles many requests concurrently in a single thread. A global variable `current_request_id`
would be overwritten by whichever request ran last; a thread-local doesn't help because all requests
share one thread. Passing `request_id` through every function pollutes every signature.

## How it works

- A `ContextVar` holds a value per *context*. Each asyncio task runs in a **copy** of the context that was
  current when it was created, so changes inside one task are invisible to others.
- Uvicorn runs each request in its own task, so binding at the start of the request is isolated.
- structlog wraps this: `bind_contextvars(request_id=…)` sets it, `merge_contextvars` (a processor)
  copies it into every event dict.

```text
request A task: bind(request_id=A) → sleep 0.2 s ─────────→ log "inside_helper" → request_id=A
request B task:          bind(request_id=B) → log "inside_helper" → request_id=B
```

That's exactly `test_concurrent_requests_never_mix_request_ids`; removing the bind made four tests fail.

## How Lexis uses it

`RequestIDMiddleware` calls `clear_contextvars()` then `bind_contextvars(request_id=…)`. The clear
guards against leftovers when a context is reused (e.g. tests calling the app in one task).

## Pitfalls

- **`BaseHTTPMiddleware`** runs the endpoint in a different task, so values set in the endpoint don't flow
  back; pure ASGI middleware avoids this (ADR 0013).
- Work started outside the request (startup, background jobs in M6) has no `request_id`; bind your own
  (`job_id`).
- Thread pools (`run_in_executor`) don't copy the context automatically unless you use
  `contextvars.copy_context().run` (`asyncio.to_thread` does copy it).

## Interview check

- *Why not a global or thread-local for the request ID in async Python?* Many requests share one thread;
  contextvars are per task.
- *What is request correlation?* One ID that links client error, access log, app logs and (M8) traces.

## Further reading

- PEP 567: https://peps.python.org/pep-0567/
- `contextvars` docs: https://docs.python.org/3/library/contextvars.html
- structlog contextvars: https://www.structlog.org/en/stable/contextvars.html
