# Runbook: set up the training environment

## When to use this

- First time training a model (M3 onwards), or on a new machine.
- `python -m training.env` fails, or torch doesn't see the GPU.
- After a plain `uv sync` removed the training stack.

## Before you start

- About 6 GB free on the drive holding the repo (`.venv`), and about 4 GB in `/home` (uv's cache):
  `df -h . /home`.
- For the GPU: an NVIDIA driver that supports CUDA 13 (`nvidia-smi` shows the driver; 620 works).
- The first install downloads about 4 GB (it took 5 min 21 s here).

## Steps

1. **Install** the training stack with the CUDA build of torch:

   ```bash
   uv sync --group training --group torch-cuda
   ```

   Without an NVIDIA GPU, use `--group torch-cpu` instead (a much smaller download). The two can't
   be combined: uv refuses (`conflicts` in `pyproject.toml`).

   uv warns `Failed to hardlink files; falling back to full copy`. That's expected: the cache is in
   `/home`, the venv on another drive (ADR 0025). Silence it with `export UV_LINK_MODE=copy`.

2. **Check** the environment:

   ```bash
   uv run python -m training.env --require-gpu
   ```

   Real output:

   ```text
   python: 3.13.18
   torch: 2.15.0+cu132
   transformers: 5.27.1
   datasets: 5.2.0
   scikit-learn: 1.10.0
   accelerate: 1.16.0
   onnx: 1.23.2
   cuda: 13.2
   device: cuda:0 NVIDIA GeForce RTX 3050 6GB Laptop GPU, 5.6 of 5.7 GB free
   ```

3. **Run** the training tests and type checks:

   ```bash
   uv run pytest -m training
   uv run pyright -p training
   ```

## Verify

`--require-gpu` exits 0 and `device` names the GPU. `uv run pytest -m training` passes, including
`test_the_gpu_is_described_when_present`, which is skipped without a GPU.

## Roll back

`uv sync` (default groups) removes the training stack and returns to the runtime + dev environment.
`uv cache prune` frees cache entries nothing uses any more; `uv cache clean torch` removes torch from
the cache. Hugging Face downloads are in `<repo>/.cache/huggingface` and can be deleted.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `CUDA is not available` | CPU build installed, or the driver isn't loaded | `uv run python -c "import torch; print(torch.__version__)"`: `+cpu` means the wrong group; otherwise check `nvidia-smi` |
| `ModuleNotFoundError: No module named 'torch'` after `uv sync` | Plain `uv sync` removes non-default groups | Step 1 again (copies from the cache, a few minutes) |
| uv reports conflicting groups | `torch-cpu` and `torch-cuda` both requested | Pick one |
| `No space left on device` | `/home` (cache) or the repo drive is full | `uv cache prune`; check `df -h . /home` |
| CUDA out of memory while training | 6 GB GPU | Smaller batch, shorter sequences, mixed precision (M3 training issues) |
| Training tests silently missing | torch not installed: `tests/training` isn't collected | Step 1; `pytest -m training` exits 5 when it collects nothing |

## Related

- [ADR 0025](../adr/0025-training-environment.md) ·
  [Concept: PyTorch builds and dependency isolation](../concepts/pytorch-builds-and-dependency-isolation.md)
