"""Describe the training environment: library versions and the device (issue #53, ADR 0025).

    uv run python -m training.env                 # print the report
    uv run python -m training.env --require-gpu   # also exit 1 if CUDA isn't usable

Run it after installing the training group, and before a long training run.
"""

import argparse
import platform
import sys
from importlib.metadata import version

import torch

# Distributions reported by version (installed by the training group).
_LIBRARIES = ("transformers", "datasets", "scikit-learn", "accelerate", "onnx")


def _device() -> tuple[str, str]:
    """(CUDA runtime version, device description), or ("not available", "cpu")."""
    if not torch.cuda.is_available():
        return "not available", "cpu"
    free, total = torch.cuda.mem_get_info(0)  # bytes; free = what a training run can still use
    name = torch.cuda.get_device_name(0)
    description = f"cuda:0 {name}, {free / 2**30:.1f} of {total / 2**30:.1f} GB free"
    return str(torch.version.cuda), description


def describe() -> dict[str, str]:
    cuda, device = _device()
    return {
        "python": platform.python_version(),
        "torch": torch.__version__,
        **{name: version(name) for name in _LIBRARIES},
        "cuda": cuda,
        "device": device,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m training.env", description=__doc__)
    parser.add_argument("--require-gpu", action="store_true", help="exit 1 without CUDA")
    args = parser.parse_args(argv)

    report = describe()
    for name, value in report.items():
        print(f"{name}: {value}")
    if args.require_gpu and report["device"] == "cpu":
        print(
            "CUDA is not available: check `nvidia-smi`, and that the torch-cuda group is "
            "installed (runbook: set up the training environment).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
