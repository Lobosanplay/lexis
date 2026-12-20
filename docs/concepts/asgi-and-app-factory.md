# Concept: ASGI, Uvicorn, FastAPI, the app factory and lifespan

- **First used in:** issue #21 · `src/lexis/main.py`, ADR 0009

## In one sentence

Uvicorn is the server that speaks HTTP; FastAPI is the application it calls through a standard
interface called ASGI. An app factory is a function that builds a fresh application on demand.

## The problem it solves

- Without a standard interface, every framework would need its own server. ASGI decouples them.
- A global, import-time `app` makes tests share one instance and makes importing a module have side
  effects (reading `.env`, connecting to databases).

## How it works

**The layers**:

```text
client ──HTTP──► Uvicorn (server: sockets, HTTP parsing, event loop)
                    │  ASGI call: app(scope, receive, send)
                    ▼
                 Starlette (routing, middleware)  ◄── FastAPI builds on it
                    ▼                                (validation, DI, OpenAPI)
                 your endpoint function
```

- **ASGI** (Asynchronous Server Gateway Interface) is the async successor of WSGI. An app is just an
  async callable `app(scope, receive, send)`. That's why httpx can call the app **directly in memory**
  (`ASGITransport`) with no server and no network.
- **Uvicorn** runs the event loop (uvloop with `[standard]`), accepts connections and calls the app.
- **FastAPI** adds type-driven validation, dependency injection and automatic OpenAPI docs.

**The app factory**: `create_app(settings)` returns a new `FastAPI` each call. Uvicorn calls it
when given `--factory`. Benefits: no import-time side effects, and tests can build many independent
apps with different settings.

**Lifespan**: code that runs once at startup (before the first request) and once at shutdown (after
the last), written as an async context manager:

```python
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # startup: open connection pools, load models
    yield  # the app serves requests while suspended here
    # shutdown: close pools, flush buffers
```

## How Lexis uses it

```bash
uv run uvicorn --factory lexis.main:create_app --reload   # from the repo root (.env is found there)
```

Real run on 2026-12-20: `/docs` → 200, `/openapi.json` → `{'title': 'Lexis', … 'version': '0.1.0'}`,
unknown path → 404, and Uvicorn logged `Application startup complete` / `Application shutdown complete`.

Tests, each seen red: a global settings object (2 failures), lifespan doing nothing, lifespan not
registered, a module-level `app` (import side effect), and a hard-coded version.

## Pitfalls

- **`httpx.ASGITransport` doesn't run the lifespan.** Startup code silently never runs in tests.
  Lexis wraps the app in `asgi_lifespan.LifespanManager`.
- Annotating an `@asynccontextmanager` function as `-> AsyncIterator[...]` is deprecated in typeshed
  (pyright reports "asynccontextmanager is deprecated"). Use `AsyncGenerator[...]`: the context manager
  needs generator methods (`athrow`, `aclose`) to deliver errors and clean up.
- Blocking work (CPU-heavy or sync I/O) inside `async def` endpoints freezes the event loop for all
  requests (see the static typing concept page: ruff's `ASYNC` rules).
- `--reload` is for development only: it watches files and restarts the process.

## Interview check

- *WSGI vs ASGI?* WSGI is synchronous, one request per worker thread at a time; ASGI is async and
  supports many concurrent requests per process, plus WebSockets and lifespan events.
- *Why an app factory?* No import-time side effects, independent instances for tests, and
  configuration injected at build time.
- *What's the lifespan for?* Creating and disposing of long-lived resources (connection pools, ML models)
  once per process, not per request.

## Further reading

- ASGI specification: https://asgi.readthedocs.io/
- FastAPI lifespan events: https://fastapi.tiangolo.com/advanced/events/
- Uvicorn settings (`--factory`): https://www.uvicorn.org/settings/
