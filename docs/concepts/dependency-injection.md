# Concept: dependency injection in FastAPI

- **First used in:** issue #21 · `src/lexis/api/dependencies.py`, ADR 0009

## In one sentence

Instead of a function fetching what it needs (importing a global, opening a connection), it
**declares** what it needs as parameters and the framework **provides** them.

## The problem it solves

Code that reaches for globals is hard to test (you must patch the global) and hides its
requirements. With DI the signature shows what the function depends on, and tests just provide
something else.

## How it works

FastAPI inspects each endpoint's parameters. A parameter annotated with `Depends(callable)` is
resolved by calling that callable (which can itself have dependencies) for each request:

```python
from typing import Annotated

from fastapi import Depends, FastAPI, Request

from lexis.core.settings import Settings


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings)]

app = FastAPI()


@app.get("/port")
async def port(settings: SettingsDep) -> dict[str, int]:
    return {"postgres_port": settings.postgres_port}
```

- `Annotated[Settings, Depends(...)]` keeps the real type (`Settings`) visible to pyright, and the
  alias `SettingsDep` avoids repeating `Depends` everywhere.
- Dependencies are cached **per request**: two parameters using the same dependency get one call.
- Dependencies with `yield` run cleanup after the response (used later for DB sessions).

**Two ways to provide settings** (both read settings once, not per request):

| | Settings on `app.state` (Lexis) | `@lru_cache get_settings()` (FastAPI tutorial) |
| --- | --- | --- |
| Scope | per app | per process |
| Tests | build an app with the settings you want | `app.dependency_overrides[get_settings] = …` and `get_settings.cache_clear()` |
| Risk | none found | first app's settings leak into later apps if the cache isn't cleared |

`app.dependency_overrides` is still the tool for swapping *other* dependencies in tests (e.g. a fake
DB session in M2).

## How Lexis uses it

`SettingsDep` from `lexis.api.dependencies`. `test_endpoints_receive_the_apps_own_settings` builds
two apps (ports 5433 and 6000) in one test and checks each endpoint sees its own. Simulating a single
shared settings object made it fail.

## Pitfalls

- `Depends(get_settings())`, calling the function, instead of `Depends(get_settings)`: you pass a
  result, not a provider.
- Heavy work in a dependency runs on **every request**; build expensive things once (lifespan) and
  inject a handle to them.
- Forgetting `Annotated` and writing `settings: Settings = Depends(...)` works, but is the older style
  and confuses type checkers about default values.

## Interview check

- *What is dependency injection?* Supplying a component's dependencies from outside instead of the
  component creating or looking them up itself.
- *How does FastAPI's `Depends` work?* FastAPI resolves the dependency graph per request, calls each
  provider (with caching within the request), and passes results as arguments.
- *How do you replace a dependency in tests?* `app.dependency_overrides[original] = replacement`, or
  build the app with test configuration (factory).

## Further reading

- FastAPI dependencies: https://fastapi.tiangolo.com/tutorial/dependencies/
- Testing with overrides: https://fastapi.tiangolo.com/advanced/testing-dependencies/
- FastAPI settings guide (the lru_cache approach): https://fastapi.tiangolo.com/advanced/settings/
