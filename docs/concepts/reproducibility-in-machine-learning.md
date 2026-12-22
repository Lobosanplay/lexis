# Concept: reproducibility in machine learning

- **First used in:** issue #56 · `training/reproducibility.py`, `training/run.py`, ADR 0028

## In one sentence

A training run is reproducible when the same code, data, config and seed give the same model and
the same metrics, and when you can prove which of those produced a given result.

## The problem it solves

- A change looks like a 2-point gain, but running the old code again gives a different number:
  was it the change, or luck?
- A bug report about a model can't be investigated if nobody can rebuild that model.
- A model card (#60) claims numbers that must be checkable.

## How it works

Training has randomness in many places, each with its own generator:

| Source | Example | Controlled by |
| --- | --- | --- |
| Weight initialisation | A new classification head | `torch.manual_seed` before the model is built |
| Dropout | Which units are zeroed in each step | torch's global generator |
| Data order | Shuffling batches each epoch | A dedicated `torch.Generator` (`shuffled_batches`) |
| Library internals | scikit-learn solvers that sample | `random_state=seed` |
| GPU kernels | Parallel sums in a different order; cuDNN picking a kernel by benchmarking | `use_deterministic_algorithms`, `cudnn.benchmark = False`, `CUBLAS_WORKSPACE_CONFIG` |

Floating point makes the GPU row matter: addition isn't associative, so `(a + b) + c` and
`a + (b + c)` can differ in the last bits. A kernel that sums in parallel, in whatever order threads
finish, gives slightly different results each time. Over thousands of steps those differences grow.

**Levels of reproducibility,** from weakest to strongest:

1. Same metrics roughly (±1 point): different seeds, same recipe. This is what you report as
   variance across seeds.
2. Same metrics within a stated tolerance: same seed, deterministic settings. Lexis's transformers
   stay within 1e-5 on the logits.
3. Bit-identical: same bytes out. Lexis's baseline does this, because one `fit` with a
   deterministic solver involves no parallel floating-point reductions.

**Provenance** completes it. Being able to rerun means nothing if you don't know *what* to rerun.
Lexis records the git commit and dirty flag, the DVC data version and the config file byte for byte,
in MLflow and in each export's `manifest.json`.

## How Lexis uses it

- `seed_everything(seed)` before anything is built; the trainer reseeds before loading a model.
- Tests run every trainer twice and compare: exactly for the baseline, within 1e-5 for the tiny
  transformer on CPU and GPU.
- `--split test` only on request, tagged on the run.
- [Feature: the training command](../features/training-command.md) · [ADR 0028](../adr/0028-training-command.md)

## Pitfalls

- **Seeding once at program start:** anything that draws a random number earlier (a library
  import, a progress bar) shifts every later draw. Seed right before building the model.
- **`DataLoader(shuffle=True)` without a generator:** the order depends on the global generator,
  so it depends on whatever used it first.
- **One seed, one number:** a single run is one sample. Report several seeds before claiming a
  small gain.
- **Reproducible but wrong:** determinism proves the result is stable, not that it's right.
  Evaluation still has to be correct, and is tested against hand-worked values.
- **Tuning on the test set:** choosing the best of N runs by test score overfits to it. Select on
  validation, and report test once.
- **Dependencies:** a new library version can change results without any code change. The lock
  file (`uv.lock`) is part of what makes a run reproducible.

## Interview check

- *Why can GPU training differ between two runs with the same seed?* Non-deterministic kernels:
  parallel reductions sum in varying order, and floating-point addition isn't associative.
- *Is bit-for-bit reproducibility always worth it?* No. Deterministic kernels can be slower; a
  stated tolerance plus variance across seeds is often the honest target.

## Further reading

- PyTorch, "Reproducibility": https://docs.pytorch.org/docs/stable/notes/randomness.html
