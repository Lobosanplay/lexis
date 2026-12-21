"""Run migrations the same way locally, in CI and in the image (ADR 0019).

    uv run python -m lexis.db.migrate upgrade        # to head (or: upgrade <revision>)
    uv run python -m lexis.db.migrate downgrade -1   # one step back
    uv run python -m lexis.db.migrate current        # revision the database is at

The scripts ship inside the package (`lexis/migrations`), so the production image, which has no
repo checkout and no alembic.ini, can run them. The database URL always comes from `Settings`.
For writing new migrations locally, the plain `alembic` CLI reads `[tool.alembic]` in pyproject.
"""

import argparse
import logging
import sys

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import URL

from lexis.core.logging import configure_logging
from lexis.core.settings import Settings
from lexis.db.engine import async_database_url

SCRIPT_LOCATION = "lexis:migrations"


def alembic_config(url: URL | None = None) -> Config:
    """Config without an ini file. `url` overrides Settings (tests use their own databases)."""
    # stdout passed explicitly: Alembic's default is bound to sys.stdout at import time, so
    # `current` would ignore any later redirection (pytest's capture, for one).
    config = Config(stdout=sys.stdout)
    config.set_main_option("script_location", SCRIPT_LOCATION)
    if url is not None:
        # Passed as an object, never as text: a URL string would carry the password around.
        config.attributes["url"] = url
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:  # pragma: no cover - only before the first migration existed
        raise RuntimeError("no migrations found in lexis/migrations/versions")
    return head


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexis.db.migrate",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,  # keep the usage lines as written
    )
    commands = parser.add_subparsers(dest="command", required=True)
    upgrade = commands.add_parser("upgrade", help="apply migrations (default: to head)")
    upgrade.add_argument("revision", nargs="?", default="head")
    downgrade = commands.add_parser("downgrade", help="revert migrations, e.g. -1 or base")
    downgrade.add_argument("revision")
    commands.add_parser("current", help="show the database's revision")
    args = parser.parse_args(argv)

    settings = Settings()
    # Alembic reports each step ("Running upgrade  -> 0001") through stdlib logging at INFO;
    # route it through Lexis's pipeline (ADR 0014), which writes to stderr. `current` prints
    # its answer to stdout, so scripts can still read it cleanly.
    configure_logging(settings)
    logging.getLogger("alembic").setLevel(logging.INFO)
    config = alembic_config(async_database_url(settings.database_dsn()))
    if args.command == "upgrade":
        command.upgrade(config, args.revision)
    elif args.command == "downgrade":
        command.downgrade(config, args.revision)
    else:
        command.current(config, verbose=False)
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised by the image smoke test
    raise SystemExit(main(sys.argv[1:]))
