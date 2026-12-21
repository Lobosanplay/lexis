"""Shared pytest configuration and fixtures.

Markers: tests are marked by folder, so `pytest -m unit` works without decorating every test
(tests/unit/** -> unit, tests/integration/** -> integration, tests/contract/** -> contract,
tests/training/** -> training).

App fixtures (ADR 0009): `settings` -> `app` -> `client`. Tests talk to the app in memory,
with settings built in code (never from the developer's .env or shell).
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from lexis.core.settings import Settings
from lexis.main import create_app

_TESTS_ROOT = Path(__file__).parent
_FOLDER_MARKERS = {"unit", "integration", "contract", "training"}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        folder = item.path.relative_to(_TESTS_ROOT).parts[0]
        if folder in _FOLDER_MARKERS:
            item.add_marker(folder)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Every test runs in an empty dir with no LEXIS_* vars: the developer's .env can't leak in."""
    for name in [n for n in os.environ if n.startswith("LEXIS_")]:
        monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def settings() -> Settings:
    """Settings built in code (isolated_env guarantees nothing else is read)."""
    return Settings(
        postgres_password=SecretStr("test-postgres-password"),
        redis_password=SecretStr("test-redis-password"),
        api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """In-memory HTTP client.

    LifespanManager runs startup/shutdown, which ASGITransport alone skips.
    """
    async with (
        LifespanManager(app) as manager,
        AsyncClient(transport=ASGITransport(app=manager.app), base_url="http://test") as http,
    ):
        yield http
