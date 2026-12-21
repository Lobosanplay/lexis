# 0005: Access logs recorded `/me` instead of `/v1/me` for routes under a prefixed router

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-21 · **Date fixed:** 2026-12-21
- **Severity:** medium (wrong route in every access log line for nested routes; usage records in #43 and
  metrics in M7 would have inherited it)
- **Area:** api (routing, logging)
- **Issue/PR:** #40
- **Resolution:** fixed
- **Fix commit:** see PR for #40

## Symptom

`test_the_key_id_is_on_the_access_log_line` found no access-log line for `/v1/me`. The captured lines:

```text
DEBUG [('lexis.access', 'request', '/me')]
```

## How to reproduce

```python
inner = APIRouter()


@inner.get("/me/{item}")
async def me(item: str) -> dict[str, str]: ...


outer = APIRouter(prefix="/v1")
outer.include_router(inner)
app = FastAPI()
app.include_router(outer)
# GET /v1/me/42 is served, but in the ASGI scope: scope["route"].path == "/me/{item}"
```

Routes declared *directly* on a prefixed router are not affected: FastAPI adds the prefix when they are
defined.

## Root cause

FastAPI 0.168 includes routers lazily (`_IncludedRouter`). The route object in `scope["route"]` is the
original `APIRoute` with its relative path; the prefix-aware template lives only in private state
(`scope["fastapi"]["effective_route_context"].path == "/v1/me/{item}"`). `AccessLogMiddleware` reads
`scope["route"].path` (ADR 0014). It was right so far only because every route was at the root (probes) or
defined directly with its full path.

## Fix

Routes declare their **full path** (`/v1/me`), and routers don't use `prefix` (`src/lexis/api/v1.py`,
`src/lexis/api/me.py`). Only public API is used; ADR 0021 records why reading the private context was
rejected.

## Regression test

`tests/unit/test_route_templates.py::test_every_operation_is_logged_under_its_full_template`: requests
every operation in the OpenAPI schema (no key, so `/v1` answers 401 after routing) and requires the
logged `(method, route)` pairs to equal the schema's. Reintroducing the prefix made it fail.

## Prevention

- Routers have no `prefix` (AGENTS.md data-access/API rules).
- Behaviour that depends on framework internals is tested over *every* route, not one example.

## Lessons / concepts

- [Structured logging](../concepts/structured-logging.md): a route template is only useful if it's exact.
- A test written for something else (`api_key_id` on the access log) found this; reading the actual
  log lines beat assuming.
