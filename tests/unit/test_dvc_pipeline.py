"""The DVC pipeline matches the code it runs (issue #54, ADR 0026).

CI has no data (the DVC remote is a local folder), so it can't run `dvc repro`. These checks catch
the mistakes that would only show up there: a renamed step, an output outside `data/`, or a stage
that doesn't depend on the code that produces its output.
"""

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = "training/data/sentiment.py"


def _stages() -> dict[str, dict[str, Any]]:
    pipeline: dict[str, Any] = yaml.safe_load((REPO_ROOT / "dvc.yaml").read_text())
    stages: dict[str, dict[str, Any]] = pipeline["stages"]
    return stages


def test_the_sentiment_stages_run_the_real_steps() -> None:
    stages = _stages()

    assert stages["download_sentiment"]["cmd"].startswith(
        "python -m training.data.sentiment download "
    )
    assert stages["prepare_sentiment"]["cmd"].startswith(
        "python -m training.data.sentiment prepare "
    )


def test_every_stage_depends_on_its_code_and_writes_under_data() -> None:
    for name, stage in _stages().items():
        assert SCRIPT in stage["deps"], f"{name}: a code change wouldn't rerun it"
        assert stage["outs"], name
        assert all(str(out).startswith("data/") for out in stage["outs"]), name


def test_prepare_reads_what_download_writes() -> None:
    stages = _stages()

    assert stages["download_sentiment"]["outs"] == ["data/raw/sentiment"]
    assert "data/raw/sentiment" in stages["prepare_sentiment"]["deps"]


def test_the_lockfile_is_committed_with_the_pipeline() -> None:
    # dvc.lock pins the hash of every output: without it, `dvc pull` has nothing to fetch.
    lock: dict[str, Any] = yaml.safe_load((REPO_ROOT / "dvc.lock").read_text())

    assert set(lock["stages"]) == set(_stages())


def test_usage_analytics_are_off() -> None:
    # DVC sends anonymous usage reports by default; this project doesn't (.dvc/config).
    assert "analytics = false" in (REPO_ROOT / ".dvc" / "config").read_text()
