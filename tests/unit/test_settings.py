"""Settings policy (ADR 0007).

env > .env > defaults, secrets hidden, fail fast, production guard.
"""

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from lexis.core.settings import Environment, Settings


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Run each test in an empty dir with no LEXIS_* vars, so the developer's .env can't leak in."""
    for name in list(os.environ):
        if name.startswith("LEXIS_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def minimal_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "pg-secret-value")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "redis-secret-value")


@pytest.mark.usefixtures("minimal_env")
def test_defaults_apply_when_only_required_secrets_are_set() -> None:
    settings = Settings()

    assert settings.env is Environment.DEVELOPMENT
    assert settings.log_level == "INFO"
    assert settings.postgres_host == "127.0.0.1"
    assert settings.postgres_port == 5432
    assert settings.redis_port == 6379


def test_env_file_is_read(isolated_env: Path) -> None:
    (isolated_env / ".env").write_text(
        "LEXIS_POSTGRES_PASSWORD=from-file\nLEXIS_REDIS_PASSWORD=from-file\nLEXIS_POSTGRES_PORT=5433\n"
    )

    settings = Settings()

    assert settings.postgres_port == 5433


def test_real_environment_variable_beats_env_file(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (isolated_env / ".env").write_text(
        "LEXIS_POSTGRES_PASSWORD=x\nLEXIS_REDIS_PASSWORD=x\nLEXIS_POSTGRES_PORT=5433\n"
    )
    monkeypatch.setenv("LEXIS_POSTGRES_PORT", "6000")

    assert Settings().postgres_port == 6000


def test_missing_postgres_credentials_fail_fast_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "x")

    with pytest.raises(ValidationError, match="LEXIS_POSTGRES_PASSWORD or LEXIS_DATABASE_URL"):
        Settings()


def test_missing_redis_credentials_fail_fast_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "x")

    with pytest.raises(ValidationError, match="LEXIS_REDIS_PASSWORD or LEXIS_REDIS_URL"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_invalid_values_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PORT", "not-a-port")

    with pytest.raises(ValidationError, match="postgres_port"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_secrets_never_appear_in_repr_or_str() -> None:
    settings = Settings()

    for rendered in (repr(settings), str(settings), str(settings.model_dump())):
        assert "pg-secret-value" not in rendered
        assert "redis-secret-value" not in rendered


@pytest.mark.usefixtures("minimal_env")
def test_secrets_are_still_readable_on_purpose() -> None:
    password = Settings().postgres_password

    assert password is not None  # narrows `SecretStr | None` to `SecretStr` for the type checker
    assert password.get_secret_value() == "pg-secret-value"


def test_database_url_is_built_from_parts_with_password_url_encoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "p@ss:/word")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "r@d:s")

    settings = Settings()

    assert (
        settings.database_dsn().get_secret_value()
        == "postgresql://lexis:p%40ss%3A%2Fword@127.0.0.1:5432/lexis"
    )
    assert settings.redis_dsn().get_secret_value() == "redis://:r%40d%3As@127.0.0.1:6379/0"


def test_full_urls_override_parts_and_make_part_passwords_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_DATABASE_URL", "postgresql://u:p@db.internal:5432/prod")
    monkeypatch.setenv("LEXIS_REDIS_URL", "rediss://:p@cache.internal:6380/0")

    settings = Settings()

    assert settings.database_dsn().get_secret_value() == "postgresql://u:p@db.internal:5432/prod"
    assert settings.redis_dsn().get_secret_value() == "rediss://:p@cache.internal:6380/0"


@pytest.mark.parametrize(
    "variable", ["LEXIS_POSTGRES_PASSWORD", "LEXIS_REDIS_PASSWORD", "LEXIS_DATABASE_URL"]
)
def test_production_rejects_placeholder_secrets(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv("LEXIS_ENV", "production")
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "a-real-strong-value")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "another-real-value")
    monkeypatch.setenv(variable, "change-me-local-only")

    with pytest.raises(ValidationError, match="placeholder"):
        Settings()


def test_production_accepts_real_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_ENV", "production")
    monkeypatch.setenv("LEXIS_DATABASE_URL", "postgresql://u:strong@db.internal:5432/prod")
    monkeypatch.setenv("LEXIS_REDIS_URL", "rediss://:strong@cache.internal:6380/0")

    assert Settings().env is Environment.PRODUCTION


def test_development_allows_placeholder_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "change-me-local-only")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "change-me-local-only")

    assert Settings().env is Environment.DEVELOPMENT


@pytest.mark.usefixtures("minimal_env")
def test_settings_are_immutable() -> None:
    settings = Settings()

    with pytest.raises(ValidationError):
        settings.postgres_port = 1
