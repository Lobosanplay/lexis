"""The public OpenAPI contract, built reproducibly (ADR 0016).

`contract_schema()` is what gets committed as docs/api/openapi.json (by
scripts/export_openapi.py) and compared against it (tests/contract/test_openapi_snapshot.py).

It's built from the code defaults only, never from the environment or `.env`: since #25 the
input limits appear in the schema (`maxLength`, `maxItems`), so a local override would
otherwise change the contract.
"""

import json
from typing import Any

from fastapi import FastAPI
from pydantic import SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from lexis.core.settings import Settings
from lexis.main import create_app


class _DefaultsOnlySettings(Settings):
    """Settings that read only the values passed in code (no env vars, no .env)."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)


def contract_settings() -> Settings:
    # Secrets are required but never used: building the schema opens no connections.
    placeholder = SecretStr("contract-only")
    return _DefaultsOnlySettings(
        postgres_password=placeholder,
        redis_password=placeholder,
        api_key_pepper=SecretStr("contract-only-pepper-xxxxxxxxxxxxxxxx"),
        admin_token=SecretStr("contract-only-admin-xxxxxxxxxxxxxxxxx"),
    )


def contract_app() -> FastAPI:
    return create_app(contract_settings(), readiness_checks=[])


def contract_schema() -> dict[str, Any]:
    return contract_app().openapi()


def render(schema: dict[str, Any]) -> str:
    """Stable text form: 2-space indent, FastAPI's key order, UTF-8, trailing newline."""
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
