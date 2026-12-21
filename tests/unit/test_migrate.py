"""Migration tooling without a database (issue #38, ADR 0019)."""

import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import make_url

import lexis
from lexis.core.checks import SchemaCheck
from lexis.core.settings import Settings
from lexis.db import migrate
from lexis.main import create_app


def test_migrations_ship_inside_the_package() -> None:
    # The production image contains only the installed package, not the repo (ADR 0017).
    versions = Path(lexis.__file__).parent / "migrations" / "versions"

    assert (
        sorted(p.name for p in versions.glob("*.py"))[0]
        == "0001_create_api_keys_and_usage_events.py"
    )


def test_head_is_the_first_revision_for_now() -> None:
    assert migrate.head_revision() == "0001"


def test_config_points_at_the_packaged_scripts_and_carries_the_url() -> None:
    url = make_url("postgresql+asyncpg://u:p@db/lexis")
    config = migrate.alembic_config(url)

    assert config.get_main_option("script_location") == "lexis:migrations"
    assert config.attributes["url"] is url


# Run in a fresh interpreter: in this test process other imports may already have registered
# every model, which would hide a module missing from lexis.db.models.
_REGISTRY_PROBE = """
import importlib, pkgutil, lexis
from lexis.db.models import metadata
registered = set(metadata.tables)
for module in pkgutil.walk_packages(lexis.__path__, "lexis."):
    if not module.name.startswith("lexis.migrations"):  # env.py needs a running Alembic
        importlib.import_module(module.name)
print(sorted(set(metadata.tables) - registered))
"""


def test_every_model_is_registered_for_autogenerate() -> None:
    # env.py compares against lexis.db.models.metadata only: a model module not imported there
    # is invisible, and autogenerate would write a migration that DROPS its table.
    result = subprocess.run(  # noqa: S603 - fixed arguments, the current interpreter
        [sys.executable, "-c", _REGISTRY_PROBE], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]", "import the module in src/lexis/db/models.py"


def test_unknown_commands_are_rejected() -> None:
    with pytest.raises(SystemExit):
        migrate.main(["sideways"])


def test_ready_includes_the_schema_check_by_default() -> None:
    app = create_app(
        Settings(
            postgres_password=SecretStr("x"),
            redis_password=SecretStr("x"),
            api_key_pepper=SecretStr("test-pepper-xxxxxxxxxxxxxxxxxxxxxxxx"),
            admin_token=SecretStr("test-admin-token-xxxxxxxxxxxxxxxxxxx"),
        )
    )

    [schema] = [c for c in app.state.readiness_checks if isinstance(c, SchemaCheck)]
    assert schema.expected == migrate.head_revision()
