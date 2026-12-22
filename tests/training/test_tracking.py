"""Run naming, tags and config logging, without a server (issue #55, ADR 0027)."""

import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from training.tracking import GitState, TrackingError

from training import tracking

NOW = datetime(2026, 12, 22, 14, 30, 5, tzinfo=UTC)
CLEAN = GitState(commit="4176c6c" + "0" * 33, dirty=False)


# --- names -----------------------------------------------------------------------------------


def test_a_run_is_named_task_model_time_and_commit() -> None:
    assert tracking.run_name("sentiment", "tfidf-lr", NOW, CLEAN) == (
        "sentiment-tfidf-lr-20261222-143005-4176c6c"
    )


def test_a_run_from_uncommitted_code_says_so() -> None:
    dirty = GitState(commit=CLEAN.commit, dirty=True)

    assert tracking.run_name("sentiment", "xlmr", NOW, dirty).endswith("-4176c6c-dirty")


def test_the_time_in_the_name_is_utc() -> None:
    madrid = datetime(2026, 12, 22, 15, 30, 5).astimezone()  # any aware time
    utc = madrid.astimezone(UTC)

    assert f"-{utc:%Y%m%d-%H%M%S}-" in tracking.run_name("sentiment", "xlmr", madrid, CLEAN)


@pytest.mark.parametrize("bad", ["", "Sentiment", "tfidf_lr", "-xlmr", "xlmr-", "a b", "x" * 41])
def test_task_and_model_must_be_short_lowercase_slugs(bad: str) -> None:
    with pytest.raises(TrackingError, match="lowercase slug"):
        tracking.run_name(bad, "xlmr", NOW, CLEAN)
    with pytest.raises(TrackingError, match="lowercase slug"):
        tracking.run_name("sentiment", bad, NOW, CLEAN)


# --- git -------------------------------------------------------------------------------------


def _repo(path: Path) -> Path:
    executable = shutil.which("git")
    assert executable is not None

    def git(*args: str) -> None:
        subprocess.run(  # noqa: S603 - fixed argv: git + constant arguments
            [executable, *args], cwd=path, check=True, capture_output=True
        )

    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "test")
    (path / "a.txt").write_text("a")
    git("add", "a.txt")
    git("commit", "-q", "-m", "first")
    return path


def test_a_clean_checkout_is_not_dirty(tmp_path: Path) -> None:
    state = tracking.git_state(_repo(tmp_path))

    assert len(state.commit) == 40
    assert not state.dirty


@pytest.mark.parametrize("change", ["modified", "untracked"])
def test_modified_or_new_files_make_it_dirty(tmp_path: Path, change: str) -> None:
    repo = _repo(tmp_path)
    (repo / ("a.txt" if change == "modified" else "new.py")).write_text("changed")

    assert tracking.git_state(repo).dirty


def test_without_git_tracking_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    def which(_name: str) -> None:
        return None

    monkeypatch.setattr(tracking.shutil, "which", which)

    with pytest.raises(TrackingError, match="git is not on PATH"):
        tracking.git_state()


def test_outside_a_git_repository_tracking_refuses(tmp_path: Path) -> None:
    with pytest.raises(TrackingError, match="not a git repository"):
        tracking.git_state(tmp_path)


# --- data version ----------------------------------------------------------------------------


def test_the_data_version_is_the_dvc_hash_of_the_output(tmp_path: Path) -> None:
    lock = tmp_path / "dvc.lock"
    lock.write_text(
        "schema: '2.0'\nstages:\n  prepare_sentiment:\n    cmd: x\n    outs:\n"
        "    - path: data/prepared/sentiment\n      hash: md5\n      md5: abc123.dir\n"
    )

    assert tracking.data_version("data/prepared/sentiment", lock) == "abc123.dir"


def test_an_output_dvc_does_not_know_is_an_error(tmp_path: Path) -> None:
    lock = tmp_path / "dvc.lock"
    lock.write_text("schema: '2.0'\nstages: {}\n")

    with pytest.raises(TrackingError, match="data/nope is not an output in"):
        tracking.data_version("data/nope", lock)


def test_the_real_lockfile_names_the_sentiment_data() -> None:
    assert tracking.data_version("data/prepared/sentiment").endswith(".dir")


# --- config ----------------------------------------------------------------------------------


def test_nested_config_becomes_dotted_params() -> None:
    config = {"model": {"name": "xlmr", "lr": 2e-5}, "seed": 13, "langs": ["en", "es"], "x": None}

    assert tracking.flatten(config) == {
        "model.name": "xlmr",
        "model.lr": "2e-05",
        "seed": "13",
        "langs": '["en", "es"]',
        "x": "null",
    }


# --- tracking URI ----------------------------------------------------------------------------


def test_the_server_defaults_to_the_local_compose_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)

    assert tracking.tracking_uri() == "http://127.0.0.1:5000"


def test_the_environment_can_point_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://mlflow.internal:5000")

    assert tracking.tracking_uri() == "http://mlflow.internal:5000"
