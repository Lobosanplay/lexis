"""Experiment tracking with MLflow: one naming convention, the same tags on every run (ADR 0027).

Every training run goes through `start_run`, which:

- uses one experiment per task (`sentiment`);
- names the run `<task>-<model>-<UTC yyyymmdd-hhmmss>-<short commit>[-dirty]`; there is no
  free-text name, so runs sort by time and say where their code came from;
- tags it with the git commit, whether the checkout had uncommitted changes, and the DVC hash of
  the data it reads (from `dvc.lock`, so DVC itself isn't needed at run time);
- logs the full config twice: flattened as params (to filter and compare in the UI) and as
  `config.json` (to rebuild the exact run).

The server is the compose `mlops` service (`MLFLOW_TRACKING_URI`, default `http://127.0.0.1:5000`).
This is training-side configuration: the API never reads it, so it isn't in `lexis.Settings`.
"""

import json
import os
import re
import shutil
import subprocess
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import mlflow
import yaml
from mlflow.entities import Run

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"  # also used by training.config
SLUG_MAX = 40
_SLUG = re.compile(SLUG_PATTERN)


class TrackingError(Exception):
    """A run can't be recorded as the convention requires."""


@dataclass(frozen=True)
class GitState:
    commit: str  # full SHA of HEAD
    dirty: bool  # modified or untracked files at run time


def _slug(kind: str, value: str) -> str:
    if len(value) > SLUG_MAX or not _SLUG.fullmatch(value):
        raise TrackingError(
            f"{kind} {value!r} must be a lowercase slug (a-z, 0-9, single hyphens, "
            f"at most {SLUG_MAX} characters)"
        )
    return value


def run_name(task: str, model: str, now: datetime, git: GitState) -> str:
    """`sentiment-tfidf-lr-20261222-143005-4176c6c`, plus `-dirty` for uncommitted code."""
    stamp = now.astimezone(UTC).strftime("%Y%m%d-%H%M%S")
    name = f"{_slug('task', task)}-{_slug('model', model)}-{stamp}-{git.commit[:7]}"
    return f"{name}-dirty" if git.dirty else name


def _git(repo: Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise TrackingError("git is not on PATH")
    result = subprocess.run(  # noqa: S603 - fixed argv: git + constant arguments
        [git, *args], cwd=repo, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise TrackingError(f"{repo} is not a git repository: {result.stderr.strip()}")
    return result.stdout


def git_state(repo: Path = REPO_ROOT) -> GitState:
    commit = _git(repo, "rev-parse", "HEAD").strip()
    # --porcelain lists modified, staged and untracked files; ignored ones (data/, .venv) aren't.
    dirty = bool(_git(repo, "status", "--porcelain").strip())
    return GitState(commit=commit, dirty=dirty)


def data_version(path: str, lock: Path = REPO_ROOT / "dvc.lock") -> str:
    """The hash DVC recorded for the output `path`: the same hash means the same bytes."""
    document: dict[str, Any] = yaml.safe_load(lock.read_text()) or {}
    stages: dict[str, dict[str, Any]] = document.get("stages") or {}
    for stage in stages.values():
        outs: list[dict[str, str]] = stage.get("outs", [])
        for out in outs:
            if out.get("path") == path:
                return out["md5"]
    raise TrackingError(f"{path} is not an output in {lock}; run `dvc repro` first")


def flatten(config: Mapping[str, Any], prefix: str = "") -> dict[str, str]:
    """`{"model": {"lr": 2e-5}}` -> `{"model.lr": "2e-05"}`. Non-strings as JSON (`null`, lists)."""
    params: dict[str, str] = {}
    for key, value in config.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            params.update(flatten(cast("Mapping[str, Any]", value), f"{name}."))
        else:
            params[name] = value if isinstance(value, str) else json.dumps(value)
    return params


def tracking_uri() -> str:
    return os.environ.get("MLFLOW_TRACKING_URI", DEFAULT_TRACKING_URI)


@contextmanager
def start_run(
    *,
    task: str,
    model: str,
    config: Mapping[str, Any],
    data: str,
    now: datetime | None = None,
) -> Generator[Run]:
    """Start a named, tagged run with its config logged. An exception marks it FAILED."""
    git = git_state()
    name = run_name(task, model, now or datetime.now(UTC), git)
    tags = {
        "lexis.task": task,
        "lexis.model": model,
        "git.commit": git.commit,
        "git.dirty": str(git.dirty).lower(),
        "data.path": data,
        "data.version": data_version(data),
    }
    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(task)
    with mlflow.start_run(run_name=name, tags=tags) as run:
        mlflow.log_params(flatten(config))
        mlflow.log_dict(dict(config), "config.json")
        yield run
