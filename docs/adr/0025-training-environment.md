# 0025: Training environment: its own dependency groups, two torch builds, an enforced boundary

- **Status:** accepted
- **Date:** 2026-12-21
- **Issue/PR:** #53

## Context

M3 trains models with PyTorch and Hugging Face. That stack is several GB, and the API must never
carry it: the runtime serves ONNX models with ONNX Runtime on CPU (ADR 0001, AGENTS.md §4). Training
runs locally on a 6 GB laptop GPU (RTX 3050, CUDA driver 620), while CI has no GPU. The `/home`
partition, where uv's cache lives, has about 20 GB free.

## Decision

- **Groups:** `training` (transformers, datasets, scikit-learn, accelerate, onnx) and one of two
  mutually exclusive torch groups (uv `conflicts`):
  - `torch-cuda`: torch from PyPI, whose Linux wheels are the CUDA build (CUDA 13.2 for 2.15.0).
  - `torch-cpu`: torch from PyTorch's CPU index (`explicit = true`, so the index serves only torch).
  - Locally: `uv sync --group training --group torch-cuda`. CI: `... --group torch-cpu`.
- **One torch version** everywhere: exact pin `torch==2.15.0` in both groups plus a
  `constraint-dependencies` entry, which also covers the torch that accelerate pulls in if no torch
  group is chosen. `onnx==1.23.2` is pinned the same way (newer releases were under the 7-day cooldown).
- **The `training/` package** sits at the repo root, beside `src/`. It's never installed, packaged
  or copied into the image, and pytest finds it through `pythonpath = ["."]`. Importing it loads no
  ML library. It points `HF_HOME` at `<repo>/.cache/huggingface` unless set.
- **The boundary is enforced four ways:** ruff `TID251` bans the imports in our code; a test
  imports every runtime module in a fresh interpreter and checks that no training module was
  loaded; a test checks the lockfile's runtime set (`uv export --no-default-groups`); and the image
  smoke test fails if any of them is importable.
- **CI:** a `training (cpu)` job installs the CPU build and runs `python -m training.env`, pyright
  with `training/pyrightconfig.json`, and `pytest -m training` with coverage of `training`. It's a
  required check. The root pyright config excludes `tests/training`, because the other jobs have no
  torch to resolve it.
- **Caches:** uv's cache stays in `/home` (the owner's choice; about 4 GB for this stack). uv
  can't hard-link across filesystems, so it copies into `.venv` and warns. Hugging Face downloads go
  to the repo's `.cache/` (gitignored), on the data drive.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Optional extras (`[project.optional-dependencies]`), as in uv's PyTorch guide | Extras are published in the package's metadata; groups stay local to the project |
| CUDA torch in CI too | Several GB per run and nothing uses the GPU there |
| No training tests in CI | Training code would rot unnoticed until someone trained |
| A separate project or repo for training | Two lockfiles and duplicated tooling, for one developer |
| `cache-dir = ".cache/uv"` in pyproject | uv resolves it against the *current directory* (running uv in `tests/` created `tests/.cache/`) |
| `exclude-newer = "7 days"` project-wide | Conflicts with existing lower bounds (e.g. `fastapi>=0.168.3`); every lock would re-resolve |
| uv cache on the data drive (user config or env var) | Affects every uv project, and uv fails whenever that drive isn't mounted |

## Consequences

- A plain `uv sync` (default groups) **removes** the training stack. Reinstalling copies about 6 GB
  from the cache, which takes minutes. `uv run` never removes packages.
- Some transitive packages of the training stack were under 7 days old when locked (cooldown
  policy covers direct dependencies only): cuda-pathfinder, huggingface-hub, kernels,
  markdown-it-py, protobuf, pyarrow, regex, tqdm, typer.
- With the training group installed, pre-push also runs the training tests (they're fast so far).
- pyright needs two runs: `uv run pyright` and `uv run pyright -p training`.

## Learn more

- [Concept: PyTorch builds and dependency isolation](../concepts/pytorch-builds-and-dependency-isolation.md)
- [Runbook: set up the training environment](../runbooks/set-up-the-training-environment.md)
- uv, "Using uv with PyTorch": https://docs.astral.sh/uv/guides/integration/pytorch/
