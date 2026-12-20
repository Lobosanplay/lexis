"""Write (or check) the committed OpenAPI snapshot, docs/api/openapi.json (ADR 0016).

    uv run python scripts/export_openapi.py          # regenerate after an intended API change
    uv run python scripts/export_openapi.py --check  # exit 1 with a diff if out of date

Always built from code defaults (never your env or .env): see lexis.api.contract.
"""

import argparse
import difflib
import sys
import warnings
from pathlib import Path

from lexis.api.contract import contract_schema, render

SNAPSHOT = Path(__file__).resolve().parents[1] / "docs" / "api" / "openapi.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="don't write; fail if out of date")
    args = parser.parse_args()
    # Schema-generation warnings (e.g. FastAPI's "Duplicate Operation ID") mean a broken
    # contract: fail instead of writing it, as the test suite does (filterwarnings = error).
    warnings.simplefilter("error")

    actual = render(contract_schema())
    current = SNAPSHOT.read_text(encoding="utf-8") if SNAPSHOT.exists() else ""

    if args.check:
        if actual == current:
            print(f"{SNAPSHOT.name} is up to date")
            return 0
        sys.stdout.writelines(
            difflib.unified_diff(
                current.splitlines(keepends=True),
                actual.splitlines(keepends=True),
                "snapshot",
                "app",
            )
        )
        print(f"\n{SNAPSHOT.name} is out of date: run uv run python scripts/export_openapi.py")
        return 1

    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(actual, encoding="utf-8")
    print(f"wrote {SNAPSHOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
