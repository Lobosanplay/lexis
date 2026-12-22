"""Seeds and deterministic settings for a training run (issue #56, ADR 0028).

`seed_everything` must run before any model or data loader is built:

- Python's `random`, NumPy's global generator and torch (CPU and every GPU) get the run's seed;
- torch refuses operations that have no deterministic implementation
  (`use_deterministic_algorithms`), instead of silently giving slightly different results;
- cuDNN doesn't benchmark kernels (the fastest one can differ between runs);
- cuBLAS gets a fixed workspace (`CUBLAS_WORKSPACE_CONFIG`), which CUDA needs for deterministic
  matrix products.

The data order gets its own generator (`data_generator`), so it doesn't depend on how many random
numbers something else drew first.
"""

import os
import random
from typing import Literal

import numpy as np
import torch

_CUBLAS_WORKSPACE = ":4096:8"


def seed_everything(seed: int) -> dict[str, str]:
    """Seed every generator and switch on deterministic settings; returns them for the run tags."""
    os.environ["CUBLAS_WORKSPACE_CONFIG"] = _CUBLAS_WORKSPACE  # read when CUDA starts
    random.seed(seed)
    np.random.seed(seed)  # the global generator, which scikit-learn falls back to
    torch.manual_seed(seed)  # CPU and all CUDA devices
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    return {
        "seed": str(seed),
        "deterministic_algorithms": "true",
        "cudnn_benchmark": "false",
        "cublas_workspace_config": _CUBLAS_WORKSPACE,
    }


def data_generator(seed: int) -> torch.Generator:
    generator = torch.Generator()
    generator.manual_seed(seed)
    return generator


def resolve_device(choice: Literal["auto", "cpu", "cuda"]) -> torch.device:
    if choice == "cpu":
        return torch.device("cpu")
    if torch.cuda.is_available():
        return torch.device("cuda")
    if choice == "cuda":
        raise RuntimeError('CUDA is not available (device = "cuda" in the config)')
    return torch.device("cpu")
