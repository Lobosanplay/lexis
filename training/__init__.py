"""Training pipelines (M3, ADR 0025). Never imported by the runtime (`src/lexis`).

Needs the training group: `uv sync --group training --group torch-cuda` (or `torch-cpu`).
Importing this package itself loads no ML library, so `python -m training.env` can explain
what's missing.

Type-checked with its own config, `uv run pyright -p training` (training/pyrightconfig.json): the
root config excludes tests/training, because the default environment has no torch to resolve.

Hugging Face downloads (models, datasets) go to `<repo>/.cache/huggingface` unless `HF_HOME` is
set: the libraries read it when they're imported, so it's set here, before any of them.
"""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

os.environ.setdefault("HF_HOME", str(REPO_ROOT / ".cache" / "huggingface"))
