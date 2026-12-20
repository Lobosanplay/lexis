"""Application settings: the only place Lexis reads configuration (ADR 0007).

Sources, highest priority first:
    1. real environment variables (CI, Fly.io secrets, your shell)
    2. a `.env` file in the working directory (local development only)
    3. the defaults below

Every field is read from `LEXIS_<FIELD_NAME_IN_UPPERCASE>` and must be documented in
`.env.example` (enforced by tests/contract/test_env_example.py).
"""

from enum import StrEnum
from typing import Literal, Self
from urllib.parse import quote

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values shipped in .env.example. They're fine on a laptop and forbidden in production.
_PLACEHOLDER_MARKERS = ("change-me",)


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LEXIS_",
        env_file=".env",
        env_file_encoding="utf-8",
        # .env also holds variables for other tools; unknown keys are not our concern.
        extra="ignore",
        # Settings are read once at startup and must not change while the app runs.
        frozen=True,
    )

    env: Environment = Environment.DEVELOPMENT
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # None: console in development, JSON everywhere else (ADR 0014).
    log_format: Literal["json", "console"] | None = None
    # Per-check timeout for GET /ready (seconds). Probes must answer quickly.
    ready_timeout_s: float = Field(default=2.0, gt=0, le=30)

    # --- Postgres: either the parts (local, shared with compose.yaml) or one full URL (Fly) ---
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_user: str = "lexis"
    postgres_password: SecretStr | None = None
    postgres_db: str = "lexis"
    database_url: SecretStr | None = None

    # --- Redis: same pattern ---
    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_password: SecretStr | None = None
    redis_url: SecretStr | None = None

    @model_validator(mode="after")
    def _require_credentials(self) -> Self:
        missing: list[str] = []
        if self.database_url is None and self.postgres_password is None:
            missing.append("set LEXIS_POSTGRES_PASSWORD or LEXIS_DATABASE_URL")
        if self.redis_url is None and self.redis_password is None:
            missing.append("set LEXIS_REDIS_PASSWORD or LEXIS_REDIS_URL")
        if missing:
            raise ValueError("; ".join(missing))
        return self

    @model_validator(mode="after")
    def _forbid_placeholders_in_production(self) -> Self:
        if self.env is not Environment.PRODUCTION:
            return self
        secrets = {
            "LEXIS_POSTGRES_PASSWORD": self.postgres_password,
            "LEXIS_DATABASE_URL": self.database_url,
            "LEXIS_REDIS_PASSWORD": self.redis_password,
            "LEXIS_REDIS_URL": self.redis_url,
        }
        offenders = [
            name
            for name, secret in secrets.items()
            if secret is not None
            and any(marker in secret.get_secret_value() for marker in _PLACEHOLDER_MARKERS)
        ]
        if offenders:
            raise ValueError(
                f"placeholder secret values are not allowed in production: {offenders}"
            )
        return self

    def database_dsn(self) -> SecretStr:
        """Connection URL for Postgres. The driver suffix (e.g. +asyncpg) is chosen in M2."""
        if self.database_url is not None:
            return self.database_url
        password = _secret(self.postgres_password)
        return SecretStr(
            f"postgresql://{quote(self.postgres_user, safe='')}:{quote(password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{quote(self.postgres_db, safe='')}"
        )

    def redis_dsn(self) -> SecretStr:
        """Connection URL for Redis (database 0)."""
        if self.redis_url is not None:
            return self.redis_url
        password = _secret(self.redis_password)
        return SecretStr(
            f"redis://:{quote(password, safe='')}@{self.redis_host}:{self.redis_port}/0"
        )


def _secret(value: SecretStr | None) -> str:
    # The credentials validator guarantees a value whenever the URL isn't set.
    if value is None:  # pragma: no cover - unreachable after validation
        raise RuntimeError("settings were not validated")
    return value.get_secret_value()
