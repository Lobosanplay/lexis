"""Runtime import boundary (AGENTS.md §4, ADR 0002).

ruff's TID251 only reads *our* source. This test catches the case ruff can't see:
a third-party dependency that imports torch/transformers internally. It imports
`lexis` in a fresh interpreter, so modules loaded by pytest itself don't count.
"""

import json
import subprocess
import sys

BANNED_RUNTIME_MODULES = ("torch", "transformers", "training")

_PROBE = """
import json, sys
import lexis
print(json.dumps(sorted(sys.modules)))
"""


def _modules_loaded_by_importing_lexis() -> set[str]:
    result = subprocess.run(  # noqa: S603 - fixed argv: our own interpreter + constant code
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        check=True,
    )
    loaded: list[str] = json.loads(result.stdout)
    return set(loaded)


def test_importing_lexis_does_not_load_ml_frameworks() -> None:
    loaded = _modules_loaded_by_importing_lexis()

    leaked = sorted(
        name
        for name in loaded
        for banned in BANNED_RUNTIME_MODULES
        if name == banned or name.startswith(f"{banned}.")
    )

    assert leaked == [], f"runtime imported banned modules: {leaked}"
