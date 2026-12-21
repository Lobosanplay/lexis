"""Settings policy (ADR 0007).

env > .env > defaults, secrets hidden, fail fast, production guard.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from lexis.core.settings import Environment, Settings

# `isolated_env` (tests/conftest.py, autouse): empty cwd, no LEXIS_* variables.


@pytest.fixture
def minimal_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "pg-secret-value")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "redis-secret-value")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "pepper-secret-value-xxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "admin-secret-value-xxxxxxxxxxxxxxxxx")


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
        "LEXIS_POSTGRES_PASSWORD=from-file\nLEXIS_REDIS_PASSWORD=from-file\n"
        "LEXIS_API_KEY_PEPPER=from-file-ffffffffffffffffffffffff\n"
        "LEXIS_ADMIN_TOKEN=from-file-admin-ffffffffffffffffffff\n"
        "LEXIS_POSTGRES_PORT=5433\n"
    )

    settings = Settings()

    assert settings.postgres_port == 5433


def test_real_environment_variable_beats_env_file(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (isolated_env / ".env").write_text(
        "LEXIS_POSTGRES_PASSWORD=x\nLEXIS_REDIS_PASSWORD=x\n"
        "LEXIS_API_KEY_PEPPER=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n"
        "LEXIS_ADMIN_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n"
        "LEXIS_POSTGRES_PORT=5433\n"
    )
    monkeypatch.setenv("LEXIS_POSTGRES_PORT", "6000")

    assert Settings().postgres_port == 6000


def test_missing_postgres_credentials_fail_fast_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")

    with pytest.raises(ValidationError, match="LEXIS_POSTGRES_PASSWORD or LEXIS_DATABASE_URL"):
        Settings()


def test_missing_redis_credentials_fail_fast_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")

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
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")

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
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")

    settings = Settings()

    assert settings.database_dsn().get_secret_value() == "postgresql://u:p@db.internal:5432/prod"
    assert settings.redis_dsn().get_secret_value() == "rediss://:p@cache.internal:6380/0"


@pytest.mark.parametrize(
    "variable",
    [
        "LEXIS_POSTGRES_PASSWORD",
        "LEXIS_REDIS_PASSWORD",
        "LEXIS_DATABASE_URL",
        "LEXIS_API_KEY_PEPPER",
        "LEXIS_ADMIN_TOKEN",
    ],
)
def test_production_rejects_placeholder_secrets(
    monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv("LEXIS_ENV", "production")
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "a-real-strong-value")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "another-real-value")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "a-real-pepper-from-fly-secrets-rrrrrrrrrr")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "a-real-admin-token-from-fly-rrrrrrrrrrrr")
    monkeypatch.setenv(variable, "change-me-local-only-xxxxxxxxxxxxxxxx")

    with pytest.raises(ValidationError, match="placeholder"):
        Settings()


def test_production_accepts_real_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_ENV", "production")
    monkeypatch.setenv("LEXIS_DATABASE_URL", "postgresql://u:strong@db.internal:5432/prod")
    monkeypatch.setenv("LEXIS_REDIS_URL", "rediss://:strong@cache.internal:6380/0")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "a-real-pepper-from-fly-secrets-rrrrrrrrrr")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "a-real-admin-token-from-fly-rrrrrrrrrrrr")

    assert Settings().env is Environment.PRODUCTION


def test_development_allows_placeholder_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "change-me-local-only")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "change-me-local-only")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "change-me-local-only-xxxxxxxxxxxxxxxx")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "change-me-local-only-xxxxxxxxxxxxxxxx")

    assert Settings().env is Environment.DEVELOPMENT


@pytest.mark.usefixtures("minimal_env")
def test_settings_are_immutable() -> None:
    settings = Settings()

    with pytest.raises(ValidationError):
        settings.postgres_port = 1


# --- API key pepper (issue #39, ADR 0020) ------------------------------------------------


def test_the_api_key_pepper_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "x")

    with pytest.raises(ValidationError, match="set LEXIS_API_KEY_PEPPER"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_a_short_pepper_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "x" * 31)

    with pytest.raises(ValidationError, match="api_key_pepper"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_the_pepper_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    pepper = "a-very-secret-pepper-value-pppppppppp"
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", pepper)
    settings = Settings()

    assert settings.api_key_pepper_secret().get_secret_value() == pepper
    assert pepper not in repr(settings)


# --- secrets in validation errors (bug 0004) ---------------------------------------------


@pytest.mark.parametrize(
    "broken",
    [
        {},  # pepper missing: a model-level error, pydantic shows the whole input
        {"LEXIS_API_KEY_PEPPER": "real-but-too-short"},  # field error: shows that field's input
        {"LEXIS_API_KEY_PEPPER": "p" * 40, "LEXIS_POSTGRES_PORT": "nope"},
    ],
)
def test_validation_errors_never_contain_secret_values(
    monkeypatch: pytest.MonkeyPatch, broken: dict[str, str]
) -> None:
    # A failed start is logged; the log must not carry the credentials that were set.
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "real-postgres-password")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "real-redis-password")
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "test-admin-token-xxxxxxxxxxxxxxxxxxx")
    for name, value in broken.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError) as caught:
        Settings()

    message = str(caught.value)
    for secret in ("real-postgres-password", "real-redis-password", "real-but-too-short"):
        assert secret not in message


@pytest.mark.usefixtures("minimal_env")
def test_last_used_interval_defaults_to_five_minutes_and_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings().api_key_last_used_interval_s == 300

    monkeypatch.setenv("LEXIS_API_KEY_LAST_USED_INTERVAL_S", "0")
    with pytest.raises(ValidationError, match="api_key_last_used_interval_s"):
        Settings()


# --- admin token (issue #41, ADR 0022) ----------------------------------------------------


def test_the_admin_token_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_POSTGRES_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_REDIS_PASSWORD", "x")
    monkeypatch.setenv("LEXIS_API_KEY_PEPPER", "test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx")

    with pytest.raises(ValidationError, match="set LEXIS_ADMIN_TOKEN"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_a_short_admin_token_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", "x" * 31)

    with pytest.raises(ValidationError, match="admin_token"):
        Settings()


@pytest.mark.usefixtures("minimal_env")
def test_the_admin_token_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = "a-very-secret-admin-token-aaaaaaaaaaa"
    monkeypatch.setenv("LEXIS_ADMIN_TOKEN", expected)
    settings = Settings()

    assert settings.admin_token_secret().get_secret_value() == expected
    assert expected not in repr(settings)


# --- rate limiting (issue #42, ADR 0023) -------------------------------------------------


@pytest.mark.usefixtures("minimal_env")
def test_rate_limit_and_quota_defaults() -> None:
    settings = Settings()

    assert (settings.rate_limit_requests, settings.rate_limit_window_s) == (60, 60)
    assert settings.redis_timeout_s == 0.25
    assert settings.quota_texts_per_month == 10_000


@pytest.mark.usefixtures("minimal_env")
@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LEXIS_RATE_LIMIT_REQUESTS", "0"),
        ("LEXIS_RATE_LIMIT_REQUESTS", "100001"),
        ("LEXIS_RATE_LIMIT_WINDOW_S", "0"),
        ("LEXIS_RATE_LIMIT_WINDOW_S", "86401"),
        ("LEXIS_REDIS_TIMEOUT_S", "0"),
        ("LEXIS_REDIS_TIMEOUT_S", "11"),
        ("LEXIS_QUOTA_TEXTS_PER_MONTH", "0"),
        ("LEXIS_QUOTA_TEXTS_PER_MONTH", "100000001"),
    ],
)
def test_rate_limit_settings_are_bounded(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError, match=variable.removeprefix("LEXIS_").lower()):
        Settings()
