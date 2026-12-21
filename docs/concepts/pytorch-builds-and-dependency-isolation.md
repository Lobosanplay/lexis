# Concept: PyTorch builds (CPU vs CUDA) and dependency isolation

- **First used in:** issue #53 · `pyproject.toml`, `training/`, ADR 0025

## In one sentence

PyTorch ships the same version in several builds (CPU-only, CUDA…). A project chooses which one to
install per machine, and keeps that whole stack out of the code that doesn't need it.

## The problem it solves

- A GPU speeds up training many times over, but only if torch was built for it. The CUDA build
  bundles NVIDIA libraries (cuBLAS, cuDNN…) and weighs gigabytes; the CPU build is a fraction of that.
- The API serves models with ONNX Runtime on CPU. Shipping torch in its image would add gigabytes,
  slower deploys and a bigger attack surface, for code that never runs.

## How it works

**Builds and local versions.** PyTorch encodes the build in the *local version* after `+`:
`2.15.0+cpu`, `2.15.0+cu132`. On Linux, PyPI's `torch` wheel is the CUDA build; the CPU builds live
on PyTorch's own index (`https://download.pytorch.org/whl/cpu`). Under PEP 440, `torch==2.15.0` matches
both `2.15.0+cpu` and `2.15.0+cu132`.

**Drivers vs toolkits.** The wheel bundles the CUDA *runtime* (13.2 here). The machine only needs a
compatible NVIDIA *driver* (`nvidia-smi`), not a CUDA toolkit installation.

**Choosing a build with uv.** Two dependency groups ask for the same torch from different indexes,
and declaring them conflicting lets uv lock both:

```toml
torch-cuda = ["torch==2.15.0"]
torch-cpu = ["torch==2.15.0"]

[tool.uv]
conflicts = [[{ group = "torch-cpu" }, { group = "torch-cuda" }]]

[tool.uv.sources]
torch = [{ index = "pytorch-cpu", group = "torch-cpu" }]
```

`explicit = true` on the PyTorch index means only packages pinned to it come from there, so nothing
else accidentally does.

**Isolation in layers.** One rule, "the runtime never loads the training stack", is checked at every
level where it could break:

| Layer | Check |
| --- | --- |
| Our source | ruff `TID251` banned imports |
| What actually loads | import every runtime module in a fresh interpreter, inspect `sys.modules` |
| What gets installed | the lockfile's runtime set (`uv export --no-default-groups`) |
| What ships | the image smoke test tries `import torch` inside the container |

## How Lexis uses it

- Locally: `uv sync --group training --group torch-cuda`. CI: `--group torch-cpu`, in the
  `training (cpu)` job.
- `python -m training.env` prints the versions and the device.
- [Runbook](../runbooks/set-up-the-training-environment.md) · [ADR 0025](../adr/0025-training-environment.md)

## Pitfalls

- **`pip install torch` on Linux** gets the CUDA build even on a machine without a GPU: gigabytes
  for nothing.
- **Two torch builds in one environment** can't coexist; the last install wins, silently.
- **A guard that checks too little:** Lexis's first runtime test only ran `import lexis`, which
  loads the package's `__init__.py` and nothing else. `import torch` in `lexis/main.py` passed it
  until #53.
- **Plain `uv sync`** removes groups it wasn't asked for, so the training stack disappears.
- **Hugging Face caches** default to `~/.cache/huggingface`, which can fill a small home partition.

## Interview check

- *Why not ship torch in the API?* Size, cold starts and attack surface. ONNX Runtime runs the
  exported graph.
- *What does `+cu132` mean?* A local version label: the build compiled for CUDA 13.2.
- *Does the machine need the CUDA toolkit?* No, only a compatible driver; the wheel bundles the
  runtime libraries.

## Further reading

- uv, "Using uv with PyTorch": https://docs.astral.sh/uv/guides/integration/pytorch/
- PEP 440, local version identifiers: https://peps.python.org/pep-0440/#local-version-identifiers
