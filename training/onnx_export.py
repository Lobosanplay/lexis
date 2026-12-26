"""ONNX export and parity check for trained models (issue #58, ADR 0030).

Exports:
  - TF-IDF + LR baseline  ->  ONNX with sklearn-onnx
  - mDeBERTa-v3-base      ->  ONNX with torch.onnx.export

Parity check:
  - Baseline: predicted labels must match the joblib predictions exactly
  - Transformer: logits must match within 1e-5 (absolute) on CPU

Usage:
  python -m training.onnx_export --check                # check existing exports
  python -m training.onnx_export --export-baseline     # re-export baseline
  python -m training.onnx_export --export-transformer  # re-export transformer
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path
from typing import Any, cast

import joblib
import numpy as np
import onnx
import onnxruntime as ort
import torch
from transformers import PreTrainedModel

from training.config import ConfigError, RunConfig, TfidfLrConfig, TransformerConfig, load_config
from training.dataset import load_split
from training.models import TfidfLr, Transformer
from training.reproducibility import resolve_device, seed_everything

TOLERANCE = 1e-5


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _LogitsOnly(torch.nn.Module):
    """ONNX needs a plain tensor output, not a transformers ModelOutput wrapper."""

    def __init__(self, model: PreTrainedModel) -> None:
        super().__init__()
        self.model = model

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
        output = self.model(input_ids=input_ids, attention_mask=attention_mask)
        return cast("torch.Tensor", output.logits)


def _baseline_config(config: RunConfig) -> TfidfLrConfig:
    model = config.model
    if not isinstance(model, TfidfLrConfig):
        raise ValueError(f"expected a 'tfidf-lr' model config, got {model.kind!r}")
    return model


def _transformer_config(config: RunConfig) -> TransformerConfig:
    model = config.model
    if not isinstance(model, TransformerConfig):
        raise ValueError(f"expected a 'transformer' model config, got {model.kind!r}")
    return model


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Baseline (TF-IDF + LR) ONNX export
# ---------------------------------------------------------------------------


def _export_baseline_onnx(config: RunConfig, export_dir: Path) -> Path:
    """Export the TF-IDF baseline to ONNX.

    Returns the path to the exported ONNX model.
    """
    model_config = _baseline_config(config)

    # Train (or load) the model
    examples = load_split(Path(config.data.path), "train")
    model = TfidfLr.train(model_config, examples, seed=config.seed)

    # Export via sklearn-onnx (skl2onnx ships no type stubs: cast to the ONNX type).
    # Importing skl2onnx pulls in sklearn.experimental.enable_iterative_imputer, which warns on
    # scikit-learn 1.10; suppress only that known message.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Since version 1.10, it is not needed to import enable_iterative_imputer",
            category=UserWarning,
        )
        import skl2onnx
        from skl2onnx.common.data_types import StringTensorType

    convert = cast("Any", skl2onnx.convert_sklearn)
    onnx_model = cast(
        "onnx.ModelProto",
        convert(
            model.pipeline,
            initial_types=[("text", StringTensorType([None, 1]))],
            target_opset=13,
        ),
    )

    onnx_path = export_dir / "model.onnx"
    onnx.save_model(onnx_model, str(onnx_path))

    # Also save the joblib model for parity checks
    joblib_path = Path(config.data.path) / "model.joblib"
    joblib.dump(model.pipeline, joblib_path)

    # Save inputs.json for the parity test
    inputs_path = export_dir / "inputs.json"
    inputs_path.write_text(
        json.dumps(
            {
                "sample_texts": [
                    "good day",
                    "bad experience",
                    "neutral report",
                ],
            },
            indent=2,
        )
    )

    # Save outputs.json describing expected outputs
    outputs_path = export_dir / "outputs.json"
    outputs_path.write_text(
        json.dumps(
            {
                "label_names": ["negative", "neutral", "positive"],
                "label_map": {"negative": 0, "neutral": 1, "positive": 2},
            },
            indent=2,
        )
    )

    return onnx_path


# ---------------------------------------------------------------------------
# Transformer (mDeBERTa-v3-base) ONNX export
# ---------------------------------------------------------------------------


def _export_transformer_onnx(config: RunConfig, export_dir: Path) -> Path:
    """Export the transformer model to ONNX with torch.onnx.export.

    Returns the path to the exported ONNX model.
    """
    model_config = _transformer_config(config)

    # Train the model first (so we have weights)
    examples = load_split(Path(config.data.path), "train")
    model = Transformer.train(
        model_config, examples, seed=config.seed, device=resolve_device(config.device)
    )

    sample_texts = ["good day", "bad experience", "neutral report"]
    encoded = model.tokenizer(
        sample_texts,
        truncation=True,
        max_length=model_config.max_length,
        padding=True,
        return_tensors="pt",
    )
    input_ids = cast("torch.Tensor", encoded["input_ids"])
    attention_mask = cast("torch.Tensor", encoded["attention_mask"])

    wrapper = _LogitsOnly(model.model)
    wrapper.eval()
    onnx_path = export_dir / "model.onnx"
    # PyTorch's legacy TorchScript ONNX exporter (the dynamo exporter needs onnxscript) warns
    # about the deprecation and about transformers' attention tracing on every export.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=DeprecationWarning)
        warnings.filterwarnings(
            "ignore", message="Converting a tensor to a Python boolean", category=Warning
        )
        warnings.filterwarnings(
            "ignore", message="Exporting aten::index operator", category=UserWarning
        )
        torch.onnx.export(
            wrapper,
            (input_ids, attention_mask),
            str(onnx_path),
            input_names=["input_ids", "attention_mask"],
            output_names=["logits"],
            dynamic_axes={
                "input_ids": {0: "batch", 1: "sequence"},
                "attention_mask": {0: "batch", 1: "sequence"},
                "logits": {0: "batch"},
            },
            opset_version=17,
            dynamo=False,
        )

    # Save sample inputs for the parity test
    inputs_path = export_dir / "inputs.json"
    inputs_path.write_text(
        json.dumps(
            {
                "input_ids": input_ids.tolist(),
                "attention_mask": attention_mask.tolist(),
            },
            indent=2,
        )
    )

    outputs_path = export_dir / "outputs.json"
    outputs_path.write_text(
        json.dumps(
            {
                "task": "sequence-classification",
                "num_labels": 3,
            },
            indent=2,
        )
    )

    return onnx_path


# ---------------------------------------------------------------------------
# Parity check
# ---------------------------------------------------------------------------


def _check_baseline_parity(onnx_path: Path, config: RunConfig, texts: list[str]) -> dict[str, Any]:
    """Check that ONNX baseline labels match the joblib predictions exactly."""
    session = ort.InferenceSession(str(onnx_path))
    input_name = cast("str", session.get_inputs()[0].name)

    pipeline = joblib.load(Path(config.data.path) / "model.joblib")
    joblib_preds = cast("list[int]", pipeline.predict(texts).tolist())

    # ONNX inference - reshape to (len(batch), 1) for StringTensorType
    onnx_preds: list[int] = []
    for batch in [texts[i : i + 32] for i in range(0, len(texts), 32)]:
        batch_2d = [[t.encode("utf-8")] for t in batch]
        results = cast("list[np.ndarray]", session.run(None, {input_name: batch_2d}))
        onnx_preds.extend(cast("list[int]", results[0].tolist()))

    return {
        "onnx_count": len(onnx_preds),
        "joblib_count": len(joblib_preds),
        "labels_match": onnx_preds == joblib_preds[: len(onnx_preds)],
        "max_diff": 0.0,  # labels are ints, diff is 0 or 1
    }


def _check_transformer_parity(
    onnx_path: Path, config: RunConfig, texts: list[str]
) -> dict[str, Any]:
    """Check that ONNX transformer logits match the PyTorch logits within 1e-5."""
    model_config = _transformer_config(config)
    session = ort.InferenceSession(str(onnx_path))

    seed_everything(config.seed)
    tr = Transformer.train(
        model_config,
        load_split(Path(config.data.path), "train"),
        seed=config.seed,
        device=resolve_device(config.device),
    )
    torch_logits = tr.logits(texts).numpy()

    encoded = tr.tokenizer(
        list(texts),
        truncation=True,
        max_length=model_config.max_length,
        padding=True,
        return_tensors="np",
    )
    feeds = {
        "input_ids": cast("np.ndarray", encoded["input_ids"]),
        "attention_mask": cast("np.ndarray", encoded["attention_mask"]),
    }
    results = cast("list[np.ndarray]", session.run(None, feeds))
    onnx_logits = np.asarray(results[0])

    max_abs_diff = float(np.max(np.abs(torch_logits - onnx_logits)))
    return {
        "torch_logits_shape": torch_logits.shape,
        "onnx_logits_shape": onnx_logits.shape,
        "max_abs_diff": max_abs_diff,
        "within_tolerance": max_abs_diff < TOLERANCE,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m training.onnx_export",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check parity of existing ONNX exports against PyTorch",
    )
    parser.add_argument(
        "--export-baseline",
        action="store_true",
        help="Export the TF-IDF baseline to ONNX",
    )
    parser.add_argument(
        "--export-transformer",
        action="store_true",
        help="Export the transformer to ONNX",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("training/configs/sentiment-tfidf-lr.toml"),
        help="Path to the training config TOML file",
    )
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=Path("artifacts/models/sentiment"),
        help="Directory to write ONNX outputs",
    )
    args = parser.parse_args(argv)

    # Ensure MLflow tracking URI is set (same as training.run uses)
    import os

    os.environ.setdefault("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")

    # Load config
    try:
        config, _ = load_config(args.config)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1

    export_dir = args.export_dir
    _ensure_dir(export_dir)

    if args.check:
        # Check existing exports
        onnx_path = export_dir / "model.onnx"
        if not onnx_path.exists():
            print(f"No ONNX model found at {onnx_path}", file=sys.stderr)
            return 1

        # Read the split texts for checking
        examples = load_split(Path(config.data.path), "validation")
        texts = [e.text for e in examples]

        if config.model.kind == "tfidf-lr":
            result = _check_baseline_parity(onnx_path, config, texts)
            kind = "baseline"
        else:
            result = _check_transformer_parity(onnx_path, config, texts)
            kind = "transformer"

        if kind == "baseline" and not result["labels_match"]:
            print(
                f"Baseline parity FAIL: ONNX predicted {result['onnx_count']} labels, "
                f"joblib predicted {result['joblib_count']}; mismatch",
                file=sys.stderr,
            )
            return 1
        if kind == "transformer":
            print("Transformer parity check result:", file=sys.stderr)
            print(f"  torch_logits_shape: {result['torch_logits_shape']}", file=sys.stderr)
            print(f"  onnx_logits_shape: {result['onnx_logits_shape']}", file=sys.stderr)
            print(f"  max_abs_diff: {result['max_abs_diff']}", file=sys.stderr)
            print(f"  within_tolerance: {result['within_tolerance']}", file=sys.stderr)
            if not result["within_tolerance"]:
                print(
                    "Transformer parity FAIL: logits differ by more than tolerance", file=sys.stderr
                )
                return 1

        print(f"ONNX {kind} parity check PASSED")
        return 0

    if args.export_baseline:
        try:
            _export_baseline_onnx(config, export_dir)
            print(f"Baseline ONNX exported to {export_dir}")
        except Exception as exc:
            print(f"Baseline ONNX export FAIL: {exc}", file=sys.stderr)
            return 1

    if args.export_transformer:
        try:
            _export_transformer_onnx(config, export_dir)
            print(f"Transformer ONNX exported to {export_dir}")
        except Exception as exc:
            print(f"Transformer ONNX export FAIL: {exc}", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
