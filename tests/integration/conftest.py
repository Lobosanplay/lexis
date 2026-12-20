"""Integration tests use the real services and the repo's `.env` (ADR 0012).

The root `isolated_env` fixture empties the cwd and LEXIS_* vars for every test. Here the
`settings` fixture is overridden to read the repo-root `.env` that compose also uses.
"""

from pathlib import Path

import pytest

from lexis.core.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    if not (REPO_ROOT / ".env").exists():
        pytest.fail(
            "integration tests need .env: cp .env.example .env && podman compose up -d --wait"
        )
    monkeypatch.chdir(REPO_ROOT)
    return Settings()
