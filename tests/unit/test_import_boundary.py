"""Runtime import boundary (AGENTS.md §4, ADR 0002, ADR 0025).

ruff's TID251 only reads *our* source. These tests catch what ruff can't see: a third-party
dependency that imports torch/transformers internally (imports `lexis` in a fresh interpreter, so
modules loaded by pytest itself don't count), and a training library added to the runtime
dependencies (resolved from the lockfile).
"""

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# The training stack (#53): `uv sync --group training` only, never the runtime or the image.
BANNED_RUNTIME_MODULES = (
    "torch",
    "transformers",
    "datasets",
    "sklearn",
    "accelerate",
    "onnx",
    "mlflow",
    "training",
)
# The same libraries by distribution name (`sklearn` is installed as `scikit-learn`).
BANNED_RUNTIME_DISTRIBUTIONS = {
    "torch",
    "transformers",
    "datasets",
    "scikit-learn",
    "accelerate",
    "onnx",
    "mlflow-skinny",
}

# Imports every runtime module, not just the package: `import lexis` alone loads only
# lexis/__init__.py, and a banned import in lexis/main.py went unnoticed (#53).
# lexis.migrations is skipped: Alembic executes those scripts, they aren't importable modules.
_PROBE = """
import importlib, json, pkgutil, sys
import lexis
names = [m.name for m in pkgutil.walk_packages(lexis.__path__, "lexis.")]
for name in names:
    if not name.startswith("lexis.migrations"):
        importlib.import_module(name)
print(json.dumps({"imported": names, "loaded": sorted(sys.modules)}))
"""


def _probe() -> dict[str, list[str]]:
    result = subprocess.run(  # noqa: S603 - fixed argv: our own interpreter + constant code
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        check=True,
    )
    probed: dict[str, list[str]] = json.loads(result.stdout)
    return probed


def test_the_probe_imports_every_runtime_module() -> None:
    # Guard the guard: a probe that stopped at `import lexis` would pass vacuously.
    assert {"lexis.main", "lexis.api.me", "lexis.quota.service"} <= set(_probe()["imported"])


def test_importing_lexis_does_not_load_ml_frameworks() -> None:
    loaded = set(_probe()["loaded"])

    leaked = sorted(
        name
        for name in loaded
        for banned in BANNED_RUNTIME_MODULES
        if name == banned or name.startswith(f"{banned}.")
    )

    assert leaked == [], f"runtime imported banned modules: {leaked}"


def test_ruff_bans_the_same_modules() -> None:
    # Two lists of one rule: ruff checks our imports, the test above checks the loaded modules.
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    banned = config["tool"]["ruff"]["lint"]["flake8-tidy-imports"]["banned-api"]

    assert set(banned) == set(BANNED_RUNTIME_MODULES)


def test_the_runtime_dependency_set_has_no_training_libraries() -> None:
    # What the image installs: [project].dependencies and their closure, from the lockfile
    # (ADR 0017). `--no-default-groups` leaves out dev; other groups are exported only if named.
    uv = shutil.which("uv")
    if uv is None:
        pytest.fail("uv is not on PATH")
    exported = subprocess.run(  # noqa: S603 - fixed argv: uv + constant flags
        [uv, "export", "--frozen", "--no-default-groups", "--no-hashes", "--no-emit-project"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    names = {
        line.split("==")[0].split("[")[0].strip().lower()
        for line in exported.splitlines()
        if line and not line.startswith(("#", " "))
    }

    assert "fastapi" in names  # the export really lists the runtime set
    assert names & BANNED_RUNTIME_DISTRIBUTIONS == set()
