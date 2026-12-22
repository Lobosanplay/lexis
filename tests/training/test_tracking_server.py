"""A tiny run against a real MLflow server (issue #55, ADR 0027).

Needs `podman compose --profile mlops up -d --wait` (CI's training job starts it with Docker).
Marked `integration` too, so pre-push (`-m "not integration"`) doesn't need the server; without
one, these tests fail with instructions instead of silently skipping.
"""

import json
import urllib.request
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import mlflow
import pytest
from mlflow.artifacts import download_artifacts
from mlflow.tracking import MlflowClient

from training import tracking

pytestmark = pytest.mark.integration

CONFIG = {"model": {"name": "tiny", "lr": 0.1}, "seed": 13}


@pytest.fixture(scope="module")
def server() -> str:
    uri = tracking.tracking_uri()
    try:
        # S310 warns about file:// and custom schemes; the URI is our own http(s) server.
        with urllib.request.urlopen(f"{uri}/health", timeout=5):  # noqa: S310
            pass
    except OSError as error:
        pytest.fail(
            f"no MLflow server at {uri} ({error}). Start it: "
            "podman compose --profile mlops up -d --wait"
        )
    return uri


@pytest.fixture
def task(server: str) -> Iterator[str]:
    """An experiment of its own per test, deleted afterwards."""
    name = f"test-{uuid.uuid4().hex[:8]}"
    yield name
    client = MlflowClient(server)
    experiment = client.get_experiment_by_name(name)
    if experiment is not None:
        client.delete_experiment(experiment.experiment_id)


def test_a_run_logs_params_metrics_and_an_artifact(server: str, task: str) -> None:
    now = datetime(2026, 12, 22, 14, 30, 5, tzinfo=UTC)

    with tracking.start_run(
        task=task, model="tiny", config=CONFIG, data="data/prepared/sentiment", now=now
    ) as run:
        mlflow.log_metric("macro_f1", 0.5, step=1)
        mlflow.log_text("hello", "notes/hello.txt")
        run_id = run.info.run_id

    stored = MlflowClient(server).get_run(run_id)
    git = tracking.git_state()
    assert stored.info.run_name == tracking.run_name(task, "tiny", now, git)
    assert stored.info.status == "FINISHED"
    assert stored.data.params == {"model.name": "tiny", "model.lr": "0.1", "seed": "13"}
    assert stored.data.metrics == {"macro_f1": 0.5}
    tags = stored.data.tags
    assert tags["git.commit"] == git.commit
    assert tags["git.dirty"] == str(git.dirty).lower()
    assert tags["data.path"] == "data/prepared/sentiment"
    assert tags["data.version"] == tracking.data_version("data/prepared/sentiment")
    assert (tags["lexis.task"], tags["lexis.model"]) == (task, "tiny")

    # Uploaded through the server (--serve-artifacts), downloaded back the same way.
    root = Path(download_artifacts(run_id=run_id, tracking_uri=server))
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())
    assert files == ["config.json", "notes/hello.txt"]
    assert json.loads((root / "config.json").read_text()) == CONFIG
    assert (root / "notes" / "hello.txt").read_text() == "hello"


def test_a_failing_run_is_marked_failed(server: str, task: str) -> None:
    started: list[str] = []

    def train() -> None:
        with tracking.start_run(
            task=task, model="tiny", config=CONFIG, data="data/prepared/sentiment"
        ) as run:
            started.append(run.info.run_id)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        train()

    assert MlflowClient(server).get_run(started[0]).info.status == "FAILED"


def test_runs_of_a_task_share_one_experiment(server: str, task: str) -> None:
    for _ in range(2):
        with tracking.start_run(
            task=task, model="tiny", config=CONFIG, data="data/prepared/sentiment"
        ):
            pass

    experiment = MlflowClient(server).get_experiment_by_name(task)
    assert experiment is not None
    runs = MlflowClient(server).search_runs([experiment.experiment_id])
    assert len(runs) == 2
