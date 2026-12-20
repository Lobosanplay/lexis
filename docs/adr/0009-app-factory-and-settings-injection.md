# 0009: App factory, settings on `app.state`, in-memory test client

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #21

## Context

M1 creates the FastAPI app that every later feature plugs into. We need to decide how the app is
built, how endpoints get configuration (ADR 0007's `Settings`), and how tests talk to the app
without servers, networks or the developer's `.env`.

## Decision

- **Dependencies**: `fastapi` + `uvicorn[standard]` (runtime), `httpx` + `asgi-lifespan` (dev).
  Not `fastapi[standard]`. Note that FastAPI 0.168 itself depends on `opentelemetry-api`
  (the no-op API only; SDK and exporters are chosen in M8).
- **Factory only**: `lexis.main.create_app(settings: Settings | None = None) -> FastAPI`. No
  module-level `app`; run with `uvicorn --factory lexis.main:create_app`. Importing `lexis.main`
  builds nothing and reads no settings (tested in a subprocess).
- **Settings on the app**: `create_app` stores its `Settings` on `app.state.settings`; the
  `get_settings(request)` dependency returns the settings of the app handling the request, exposed
  as `SettingsDep = Annotated[Settings, Depends(get_settings)]`. Settings are read once per app,
  never per request.
- **Lifespan**: an `@asynccontextmanager` lifespan (annotated `AsyncGenerator[None]`). Today it
  records `app.state.started_at`; later it opens/closes Postgres, Redis and model sessions.
- **Tests**: fixtures `isolated_env` (autouse: empty cwd, no `LEXIS_*`), `settings` (built in code),
  `app`, `client` (`httpx.AsyncClient` over `ASGITransport`, wrapped in `asgi_lifespan.LifespanManager`
  so startup/shutdown run).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| `@lru_cache get_settings()` + `app.dependency_overrides` (FastAPI tutorial) | A process-wide cache: the first app's settings leak into every later app unless tests remember `cache_clear()`. Proven: simulating one shared settings object failed 2 tests |
| Module-level `app = create_app()` (enables `fastapi dev`) | Importing the module reads `.env` and fails without one; side effects at import |
| `fastapi[standard]` | Pulls OpenTelemetry SDK/exporters, Jinja2, email-validator, etc. that we don't need or will choose deliberately |
| Starlette `TestClient` (sync) | The codebase is async-first; async tests match production behaviour (one event loop) |
| `_env_file=None` in tests | Invisible to pyright (pydantic builds `__init__` from fields); an empty cwd achieves the same with no special argument |

## Consequences

- Every endpoint gets configuration through `SettingsDep`, never by importing a global.
- Code outside requests (workers in M6) builds its own `Settings()` once at startup.
- `uvicorn --factory` must be used everywhere (README, Containerfile in #27, Fly in M11).
- Tests can build several apps with different settings in one process.
