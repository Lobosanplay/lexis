"""App factory, settings injection and lifespan (issue #21, ADR 0009)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

import lexis
from lexis.api.dependencies import SettingsDep
from lexis.core.settings import Settings
from lexis.main import create_app


def _settings(postgres_port: int) -> Settings:
    return Settings(
        postgres_password=SecretStr("pw"),
        redis_password=SecretStr("pw"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
        postgres_port=postgres_port,
    )


def _with_settings_probe(app: FastAPI) -> FastAPI:
    """Add a test-only route that reports which settings the app injected."""

    @app.get("/_probe/settings")
    async def probe(settings: SettingsDep) -> dict[str, int]:
        return {"postgres_port": settings.postgres_port}

    return app


async def _get(app: FastAPI, path: str) -> tuple[int, object]:
    async with (
        LifespanManager(app) as manager,
        AsyncClient(transport=ASGITransport(app=manager.app), base_url="http://test") as http,
    ):
        response = await http.get(path)
        return response.status_code, response.json()


async def test_openapi_schema_is_served_with_title_and_version(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")

    assert response.status_code == 200
    info = response.json()["info"]
    assert info["title"] == "Lexis"
    assert info["version"] == lexis.__version__


async def test_interactive_docs_are_served(client: AsyncClient) -> None:
    response = await client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_endpoints_receive_the_apps_own_settings() -> None:
    app_a = _with_settings_probe(create_app(_settings(postgres_port=5433)))
    app_b = _with_settings_probe(create_app(_settings(postgres_port=6000)))

    assert await _get(app_a, "/_probe/settings") == (200, {"postgres_port": 5433})
    assert await _get(app_b, "/_probe/settings") == (200, {"postgres_port": 6000})


def test_factory_loads_settings_from_the_environment_when_none_are_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_POSTGRES_PORT", "5999")

    app = create_app()

    assert app.state.settings.postgres_port == 5999


async def test_lifespan_startup_runs(app: FastAPI) -> None:
    assert not hasattr(app.state, "started_at")

    async with LifespanManager(app):
        assert isinstance(app.state.started_at, float)


def test_importing_main_has_no_side_effects(tmp_path: Path) -> None:
    """No app is built and no settings are read at import: importing works with an empty env."""
    probe = "import json, lexis.main as m; print(json.dumps(hasattr(m, 'app')))"
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("LEXIS_")}

    result = subprocess.run(  # noqa: S603 - fixed argv: our own interpreter + constant code
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        env=clean_env,
    )

    assert json.loads(result.stdout) is False


async def test_the_rate_limiter_uses_the_apps_redis_closed_on_shutdown(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis = app.state.redis
    assert app.state.rate_limiter.redis is redis
    # A short timeout: a hanging Redis must not stall requests (fail open, ADR 0023).
    assert redis.connection_pool.connection_kwargs["socket_timeout"] == 0.25
    # And no retries: redis-py's default (3, with backoff) adds seconds per request.
    assert redis.connection_pool.connection_kwargs["retry"].get_retries() == 0
    closed: list[bool] = []

    async def aclose() -> None:
        closed.append(True)

    monkeypatch.setattr(redis, "aclose", aclose)
    async with LifespanManager(app):
        assert not closed

    assert closed == [True]
