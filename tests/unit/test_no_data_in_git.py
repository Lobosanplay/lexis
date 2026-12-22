"""Datasets are versioned by DVC, never committed to git (issue #54, ADR 0026, AGENTS.md §6)."""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# What git may track under data/: DVC pointer files and the folder placeholder. DVC writes its own
# `.gitignore` files there too (one per tracked output).
_ALLOWED_SUFFIXES = (".dvc", ".gitkeep", ".gitignore")


def _git(*args: str) -> str:
    git = shutil.which("git")
    if git is None:
        pytest.fail("git is not on PATH")
    return subprocess.run(  # noqa: S603 - fixed argv: git + constant arguments
        [git, *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout


def offenders(paths: list[str]) -> list[str]:
    return [p for p in paths if p.startswith("data/") and not p.endswith(_ALLOWED_SUFFIXES)]


def test_git_tracks_no_data_files() -> None:
    tracked = _git("ls-files", "--", "data").splitlines()

    assert offenders(tracked) == []


def test_the_rule_flags_data_but_not_pointers() -> None:
    assert offenders(["data/raw/x.jsonl", "data/prepared.dvc", "data/.gitkeep", "src/a.py"]) == [
        "data/raw/x.jsonl"
    ]


def test_gitignore_keeps_data_out() -> None:
    # `git check-ignore` exits 0 for ignored paths: a new data file can't be added by accident.
    ignored = _git("check-ignore", "data/raw/english/train.jsonl", "data/prepared/train.jsonl")

    assert ignored.splitlines() == ["data/raw/english/train.jsonl", "data/prepared/train.jsonl"]


def test_gitignore_keeps_exported_models_out() -> None:
    # `python -m training.run` writes artifacts/models/... (ADR 0028); they belong in MLflow.
    ignored = _git("check-ignore", "artifacts/models/sentiment/run/model/model.joblib")

    assert ignored.splitlines() == ["artifacts/models/sentiment/run/model/model.joblib"]
