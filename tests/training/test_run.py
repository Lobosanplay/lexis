"""The training command end to end, against a real MLflow server (issue #56, ADR 0028).

Needs `podman compose --profile mlops up -d --wait` (CI's training job starts it). The tiny data
isn't a DVC output, so `tracking.data_version` is replaced by a fixed value here.
"""

import hashlib
import json
import uuid
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from mlflow.tracking import MlflowClient

from training import run as command
from training import tracking

pytestmark = pytest.mark.integration


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A throwaway experiment, and a fixed data version for the fixture data."""

    def fixed_version(_path: str) -> str:
        return "fixture-version"

    monkeypatch.setattr(tracking, "data_version", fixed_version)
    name = f"test-{uuid.uuid4().hex[:8]}"
    yield name
    client = MlflowClient(tracking.tracking_uri())
    experiment = client.get_experiment_by_name(name)
    if experiment is not None:
        client.delete_experiment(experiment.experiment_id)


def _baseline(directory: Path, task: str, data: Path, seed: int = 13) -> Path:
    path = directory / f"{task}-tfidf-lr.toml"
    path.write_text(
        f'task = "{task}"\nseed = {seed}\ndevice = "cpu"\n\n[data]\npath = "{data}"\n\n'
        '[model]\nkind = "tfidf-lr"\n',
        encoding="utf-8",
    )
    return path


def _transformer(directory: Path, task: str, data: Path, pretrained: Path) -> Path:
    path = directory / f"{task}-tiny.toml"
    path.write_text(
        f'task = "{task}"\nseed = 13\ndevice = "cpu"\n\n[data]\npath = "{data}"\n\n'
        f'[model]\nkind = "transformer"\nname = "tiny"\npretrained = "{pretrained}"\n'
        "max_length = 16\nepochs = 3\nbatch_size = 8\nlearning_rate = 1e-3\n",
        encoding="utf-8",
    )
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_a_baseline_run_writes_a_versioned_folder_and_logs_everything(
    tmp_path: Path, task: str, tiny_data: Path
) -> None:
    config = _baseline(tmp_path, task, tiny_data)

    result = command.run(config, output_root=tmp_path / "out")

    # artifacts/models/<task>/<run name>/
    run = MlflowClient(tracking.tracking_uri()).get_run(result.run_id)
    assert run.info.run_name is not None
    assert result.output == tmp_path / "out" / task / run.info.run_name
    files = sorted(
        str(p.relative_to(result.output)) for p in result.output.rglob("*") if p.is_file()
    )
    assert files == ["config.toml", "manifest.json", "metrics.json", "model/model.joblib"]
    assert (result.output / "config.toml").read_bytes() == config.read_bytes()

    manifest = json.loads((result.output / "manifest.json").read_text())
    assert manifest["run_id"] == result.run_id
    assert manifest["run_name"] == run.info.run_name
    assert manifest["git_commit"] == tracking.git_state().commit
    assert manifest["data_version"] == "fixture-version"
    assert manifest["split"] == "validation"
    assert manifest["files"] == {
        name: _sha256(result.output / name) for name in files if name != "manifest.json"
    }

    metrics = json.loads((result.output / "metrics.json").read_text())
    assert metrics["split"] == "validation"
    assert set(metrics["report"]) == {"overall", "en", "es"}
    logged = run.data.metrics
    assert logged["validation.overall.macro_f1"] == metrics["report"]["overall"]["macro_f1"]
    assert (
        logged["validation.es.positive.recall"]
        == metrics["report"]["es"]["per_class"]["positive"]["recall"]
    )
    assert run.data.tags["eval.split"] == "validation"
    assert run.data.tags["determinism.deterministic_algorithms"] == "true"
    assert run.data.tags["device"] == "cpu"
    uploaded = {a.path for a in MlflowClient(tracking.tracking_uri()).list_artifacts(result.run_id)}
    assert {"config.toml", "manifest.json", "metrics.json", "model", "config.json"} <= uploaded


def test_rerunning_the_baseline_reproduces_it_exactly(
    tmp_path: Path, task: str, tiny_data: Path
) -> None:
    config = _baseline(tmp_path, task, tiny_data)

    first = command.run(config, output_root=tmp_path / "a")
    second = command.run(config, output_root=tmp_path / "b")

    for name in ("metrics.json", "model/model.joblib"):
        assert (first.output / name).read_bytes() == (second.output / name).read_bytes(), name


def test_the_test_split_is_only_used_when_asked_for(
    tmp_path: Path, task: str, tiny_data: Path
) -> None:
    result = command.run(_baseline(tmp_path, task, tiny_data), split="test", output_root=tmp_path)

    run = MlflowClient(tracking.tracking_uri()).get_run(result.run_id)
    assert run.data.tags["eval.split"] == "test"
    assert all(name.startswith("test.") for name in run.data.metrics)


def test_a_transformer_run_logs_its_loss_per_epoch(
    tmp_path: Path, task: str, tiny_data: Path, tiny_pretrained: Path
) -> None:
    config = _transformer(tmp_path, task, tiny_data, tiny_pretrained)

    result = command.run(config, output_root=tmp_path / "out")

    client = MlflowClient(tracking.tracking_uri())
    assert [m.step for m in client.get_metric_history(result.run_id, "train.loss")] == [1, 2, 3]
    assert (result.output / "model" / "model.safetensors").is_file()
    assert "validation.overall.macro_f1" in client.get_run(result.run_id).data.metrics


def test_an_exported_model_can_be_evaluated_again(
    tmp_path: Path, task: str, tiny_data: Path
) -> None:
    trained = command.run(_baseline(tmp_path, task, tiny_data), output_root=tmp_path / "out")
    before = sorted(tmp_path.rglob("*"))

    again = command.evaluate_exported(trained.output, split="validation")

    run = MlflowClient(tracking.tracking_uri()).get_run(again.run_id)
    assert run.data.tags["lexis.evaluated_from"] == trained.output.name
    assert again.report == json.loads((trained.output / "metrics.json").read_text())["report"]
    assert sorted(tmp_path.rglob("*")) == before  # nothing new written


def test_an_existing_output_folder_is_never_overwritten(
    tmp_path: Path, task: str, tiny_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fixed_name(*_args: object) -> str:
        return f"{task}-tfidf-lr-fixed"

    monkeypatch.setattr(tracking, "run_name", fixed_name)
    (tmp_path / task / f"{task}-tfidf-lr-fixed").mkdir(parents=True)

    with pytest.raises(FileExistsError):
        command.run(_baseline(tmp_path, task, tiny_data), output_root=tmp_path)


def test_the_command_line_trains_and_reports_the_folder(
    tmp_path: Path, task: str, tiny_data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _baseline(tmp_path, task, tiny_data)

    code = command.main(["--config", str(config), "--output-root", str(tmp_path / "out")])

    assert code == 0
    assert str(tmp_path / "out" / task) in capsys.readouterr().out


def test_a_bad_config_exits_1_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = tmp_path / "bad.toml"
    config.write_text('task = "sentiment"\nseed = 1\n[model]\nkind = "svm"\n', encoding="utf-8")

    assert command.main(["--config", str(config)]) == 1
    assert "config error" in capsys.readouterr().err


def test_the_command_line_evaluates_an_export_again(
    tmp_path: Path, task: str, tiny_data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    trained = command.run(_baseline(tmp_path, task, tiny_data), output_root=tmp_path / "out")
    capsys.readouterr()

    assert command.main(["--evaluate", str(trained.output), "--split", "test"]) == 0
    out = capsys.readouterr().out
    assert "test macro-F1" in out
    assert "exported to" not in out


@pytest.mark.parametrize("split", ["train", "dev"])
def test_only_validation_or_test_can_be_scored(tmp_path: Path, split: str) -> None:
    with pytest.raises(ValueError, match="split must be one of"):
        command.run(tmp_path / "unused.toml", split=split)
    with pytest.raises(ValueError, match="split must be one of"):
        command.evaluate_exported(tmp_path, split=split)


def test_a_run_without_a_name_stops_before_training(
    tmp_path: Path, tiny_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real start_run always names the run (tested in test_tracking_server.py).
    @contextmanager
    def unnamed(**_kwargs: object) -> Generator[SimpleNamespace]:
        yield SimpleNamespace(info=SimpleNamespace(run_name=None, run_id="x"))

    monkeypatch.setattr(tracking, "start_run", unnamed)

    with pytest.raises(RuntimeError, match="no name"):
        command.run(_baseline(tmp_path, "sentiment", tiny_data), output_root=tmp_path)
