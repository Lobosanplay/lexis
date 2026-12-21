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

# Worst case bytes per character in a JSON body: json.dumps escapes non-ASCII by default,
# so "ñ" travels as \u00f1 (6 bytes). Plus room for keys, quotes, commas and whitespace.
_JSON_BYTES_PER_CHAR = 6
_JSON_MARGIN_BYTES = 64 * 1024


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
        # Validation errors must not quote the input: it holds the secrets (bug 0004). Messages
        # still name the field and the rule, e.g. "set LEXIS_API_KEY_PEPPER", "too_short".
        hide_input_in_errors=True,
    )

    env: Environment = Environment.DEVELOPMENT
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # None: console in development, JSON everywhere else (ADR 0014).
    log_format: Literal["json", "console"] | None = None
    # Per-check timeout for GET /ready (seconds). Probes must answer quickly.
    ready_timeout_s: float = Field(default=2.0, gt=0, le=30)

    # --- Input limits (ADR 0015): checked before any inference work ---
    max_text_chars: int = Field(default=10_000, ge=1, le=1_000_000)
    max_texts_per_request: int = Field(default=32, ge=1, le=1_024)
    max_body_bytes: int = Field(default=2 * 1024 * 1024, ge=1_024, le=64 * 1024 * 1024)

    # --- Postgres: either the parts (local, shared with compose.yaml) or one full URL (Fly) ---
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_user: str = "lexis"
    postgres_password: SecretStr | None = None
    postgres_db: str = "lexis"
    database_url: SecretStr | None = None
    # Connection pool and query limits (ADR 0018).
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_s: float = Field(default=5.0, gt=0, le=60)
    db_statement_timeout_ms: int = Field(default=5_000, ge=100, le=600_000)

    # --- Redis: same pattern ---
    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_password: SecretStr | None = None
    redis_url: SecretStr | None = None
    # Connect and command timeout. Short: if Redis hangs, requests go on without a rate limit
    # instead of waiting (fail open, ADR 0023).
    redis_timeout_s: float = Field(default=0.25, gt=0, le=10)

    # Key for HMAC-hashing API key secrets (ADR 0020). Required (validator below): without it no
    # key can be issued or checked. Changing it invalidates every issued key. Typed optional
    # like the passwords so `Settings()` type-checks; read it through `api_key_pepper_secret()`.
    api_key_pepper: SecretStr | None = Field(default=None, min_length=32)
    # Bearer token for /admin (ADR 0022). Required like the pepper; read: `admin_token_secret()`.
    admin_token: SecretStr | None = Field(default=None, min_length=32)
    # `last_used_at` is written at most once per interval per key, not on every request (ADR 0021).
    api_key_last_used_interval_s: int = Field(default=300, ge=1, le=86_400)

    # Requests per key per sliding window (ADR 0023). A key's own `rate_limit` overrides it.
    rate_limit_requests: int = Field(default=60, ge=1, le=100_000)
    rate_limit_window_s: int = Field(default=60, ge=1, le=86_400)
    # Texts per key per UTC calendar month (ADR 0024). A key's own `monthly_quota` overrides it.
    quota_texts_per_month: int = Field(default=10_000, ge=1, le=100_000_000)

    @model_validator(mode="after")
    def _require_credentials(self) -> Self:
        missing: list[str] = []
        if self.database_url is None and self.postgres_password is None:
            missing.append("set LEXIS_POSTGRES_PASSWORD or LEXIS_DATABASE_URL")
        if self.redis_url is None and self.redis_password is None:
            missing.append("set LEXIS_REDIS_PASSWORD or LEXIS_REDIS_URL")
        if self.api_key_pepper is None:
            missing.append("set LEXIS_API_KEY_PEPPER (at least 32 characters)")
        if self.admin_token is None:
            missing.append("set LEXIS_ADMIN_TOKEN (at least 32 characters)")
        if missing:
            raise ValueError("; ".join(missing))
        return self

    @model_validator(mode="after")
    def _body_limit_fits_the_largest_valid_batch(self) -> Self:
        # Otherwise a valid request would get a 413 instead of a useful error.
        required = minimum_body_bytes(self)
        if self.max_body_bytes < required:
            raise ValueError(
                f"LEXIS_MAX_BODY_BYTES={self.max_body_bytes} is too small for "
                f"LEXIS_MAX_TEXTS_PER_REQUEST x LEXIS_MAX_TEXT_CHARS; it must be >= {required}"
            )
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
            "LEXIS_API_KEY_PEPPER": self.api_key_pepper,
            "LEXIS_ADMIN_TOKEN": self.admin_token,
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
        """Connection URL for Postgres, driver-neutral. `lexis.db.engine` adds `+asyncpg`."""
        if self.database_url is not None:
            return self.database_url
        password = _secret(self.postgres_password)
        return SecretStr(
            f"postgresql://{quote(self.postgres_user, safe='')}:{quote(password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{quote(self.postgres_db, safe='')}"
        )

    def api_key_pepper_secret(self) -> SecretStr:
        """The pepper for API key hashes (guaranteed present after validation)."""
        return SecretStr(_secret(self.api_key_pepper))

    def admin_token_secret(self) -> SecretStr:
        """The admin bearer token (guaranteed present after validation)."""
        return SecretStr(_secret(self.admin_token))

    def redis_dsn(self) -> SecretStr:
        """Connection URL for Redis (database 0)."""
        if self.redis_url is not None:
            return self.redis_url
        password = _secret(self.redis_password)
        return SecretStr(
            f"redis://:{quote(password, safe='')}@{self.redis_host}:{self.redis_port}/0"
        )


def minimum_body_bytes(settings: Settings) -> int:
    """Smallest body limit that still fits the largest valid text batch, in the worst case."""
    worst_case = settings.max_texts_per_request * settings.max_text_chars * _JSON_BYTES_PER_CHAR
    return worst_case + _JSON_MARGIN_BYTES


def _secret(value: SecretStr | None) -> str:
    # The credentials validator guarantees a value whenever the URL isn't set.
    if value is None:  # pragma: no cover - unreachable after validation
        raise RuntimeError("settings were not validated")
    return value.get_secret_value()
