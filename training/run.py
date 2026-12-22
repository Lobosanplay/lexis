"""Train, evaluate and export a model from one config file (issue #56, ADR 0028).

    uv run python -m training.run --config training/configs/sentiment-tfidf-lr.toml
    uv run python -m training.run --config ... --split test     # the test set: only when asked
    uv run python -m training.run --evaluate artifacts/models/sentiment/<run name> --split test

One MLflow run per call (training.tracking). A training run writes

    artifacts/models/<task>/<run name>/
        model/          the model (joblib for the baseline, save_pretrained for transformers)
        config.toml     the config file, byte for byte
        metrics.json    {"split": ..., "report": {overall, en, es}}
        manifest.json   run, git commit, data version, settings, sha256 of every file above

and uploads the folder to the run. `--evaluate` scores an exported model again (a new run tagged
`lexis.evaluated_from`) and writes nothing.

Evaluation uses `validation` unless `--split test` is given, and the split is tagged on the run:
choosing between runs by their test score would be tuning on the test set.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import mlflow

from training import REPO_ROOT, tracking
from training.config import ConfigError, RunConfig, load_config
from training.dataset import Example, load_split
from training.evaluate import Report, evaluate, metrics_for_mlflow
from training.models import Classifier, load_model, train_model
from training.reproducibility import resolve_device, seed_everything

DEFAULT_OUTPUT_ROOT = REPO_ROOT / "artifacts" / "models"
EVALUATION_SPLITS = ("validation", "test")  # never "train": scoring on training data says little


@dataclass(frozen=True)
class RunResult:
    run_id: str
    report: Report


@dataclass(frozen=True)
class TrainResult(RunResult):
    output: Path  # the exported folder


def _check_split(split: str) -> None:
    if split not in EVALUATION_SPLITS:
        raise ValueError(f"split must be one of {EVALUATION_SPLITS}, not {split!r}")


def _data_root(config: RunConfig) -> Path:
    path = Path(config.data.path)
    return path if path.is_absolute() else REPO_ROOT / path


def _score(model: Classifier, examples: Sequence[Example], split: str) -> Report:
    predictions = model.predict([e.text for e in examples])
    report = evaluate([e.label for e in examples], predictions, [e.lang for e in examples])
    mlflow.log_metrics(metrics_for_mlflow(report, split))
    return report


def _write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _export(
    out: Path, model: Classifier, raw_config: bytes, report: Report, info: dict[str, Any]
) -> None:
    model.save(out / "model")  # creates out/; fails if the model folder exists
    (out / "config.toml").write_bytes(raw_config)
    _write_json(out / "metrics.json", {"split": info["split"], "report": report})
    files = {
        path.relative_to(out).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }
    _write_json(out / "manifest.json", {**info, "files": files})


def _tags(split: str, device: str, determinism: dict[str, str]) -> dict[str, str]:
    return {
        "eval.split": split,
        "device": device,
        **{f"determinism.{name}": value for name, value in determinism.items()},
    }


def run(
    config_path: Path, *, split: str = "validation", output_root: Path = DEFAULT_OUTPUT_ROOT
) -> TrainResult:
    """Train → evaluate → export, as one MLflow run."""
    _check_split(split)
    config, raw = load_config(config_path)
    determinism = seed_everything(config.seed)  # before any model or data loader exists
    device = resolve_device(config.device)
    data = _data_root(config)
    train, held_out = load_split(data, "train"), load_split(data, split)

    with tracking.start_run(
        task=config.task,
        model=config.model.name,
        config=config.model_dump(mode="json"),
        data=config.data.path,
    ) as active:
        name = active.info.run_name
        if name is None:  # start_run always names the run; this narrows the type
            raise RuntimeError("the MLflow run has no name")
        out = output_root / config.task / name
        if out.exists():  # checked before training, not after an hour of it
            raise FileExistsError(f"{out} already exists; exports are never overwritten")
        mlflow.set_tags(_tags(split, device.type, determinism))

        model = train_model(config.model, train, seed=config.seed, device=device)
        for epoch, loss in enumerate(model.history, start=1):
            mlflow.log_metric("train.loss", loss, step=epoch)
        report = _score(model, held_out, split)

        git = tracking.git_state()
        info = {
            "run_id": active.info.run_id,
            "run_name": name,
            "git_commit": git.commit,
            "git_dirty": git.dirty,
            "data_path": config.data.path,
            "data_version": tracking.data_version(config.data.path),
            "split": split,
            "device": device.type,
            "determinism": determinism,
        }
        _export(out, model, raw, report, info)
        mlflow.log_artifacts(str(out))
    return TrainResult(run_id=active.info.run_id, report=report, output=out)


def evaluate_exported(model_dir: Path, *, split: str = "validation") -> RunResult:
    """Score an exported model again, as a new run. Writes nothing to `model_dir`."""
    _check_split(split)
    config, _ = load_config(model_dir / "config.toml")
    determinism = seed_everything(config.seed)
    device = resolve_device(config.device)
    held_out = load_split(_data_root(config), split)

    with tracking.start_run(
        task=config.task,
        model=config.model.name,
        config=config.model_dump(mode="json"),
        data=config.data.path,
    ) as active:
        mlflow.set_tags(
            {**_tags(split, device.type, determinism), "lexis.evaluated_from": model_dir.name}
        )
        model = load_model(config.model, model_dir / "model", device)
        report = _score(model, held_out, split)
    return RunResult(run_id=active.info.run_id, report=report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m training.run",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--config", type=Path, help="train, evaluate and export from this file")
    source.add_argument("--evaluate", type=Path, metavar="MODEL_DIR", help="score an export again")
    parser.add_argument("--split", choices=EVALUATION_SPLITS, default="validation")
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    args = parser.parse_args(argv)

    result: RunResult
    try:
        if args.config is not None:
            result = run(args.config, split=args.split, output_root=args.output_root)
        else:
            result = evaluate_exported(args.evaluate, split=args.split)
    except ConfigError as error:
        print(f"config error: {error}", file=sys.stderr)
        return 1

    overall = result.report["overall"]
    print(f"run {result.run_id}: {args.split} macro-F1 {overall['macro_f1']:.4f}")
    for lang, scores in result.report.items():
        if lang != "overall":
            print(f"  {lang}: macro-F1 {scores['macro_f1']:.4f} (n={scores['n']})")
    if isinstance(result, TrainResult):
        print(f"exported to {result.output}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
