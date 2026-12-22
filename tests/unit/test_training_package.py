"""The `training` package without the ML stack installed (issue #53, ADR 0025).

Importing `training` must work everywhere (it's how its tests and commands start), and it points
the Hugging Face cache into the repo unless the developer chose another place.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _hf_home_after_import(env: dict[str, str]) -> str:
    result = subprocess.run(
        [sys.executable, "-c", "import os, training; print(os.environ['HF_HOME'])"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_the_hugging_face_cache_defaults_to_the_repo() -> None:
    env = {k: v for k, v in os.environ.items() if k != "HF_HOME"}

    # Same drive as the venv and the data, not /home (little space there).
    assert _hf_home_after_import(env) == str(REPO_ROOT / ".cache" / "huggingface")


def test_an_explicit_hf_home_is_respected() -> None:
    env = {**os.environ, "HF_HOME": "/somewhere/else"}

    assert _hf_home_after_import(env) == "/somewhere/else"


def test_importing_training_does_not_import_torch() -> None:
    # `python -m training.env` must be able to report "torch is not installed" instead of
    # crashing, and the unit tests run without the training group.
    result = subprocess.run(
        [sys.executable, "-c", "import sys, training; print('torch' in sys.modules)"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "False"
