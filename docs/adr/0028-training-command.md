# 0028: Training command: TOML config per run, seeded and deterministic, validation by default, versioned exports

- **Status:** accepted
- **Date:** 2026-12-22
- **Issue/PR:** #56

## Context

M3 compares a baseline with a transformer (#57), exports to ONNX (#58) and writes a model card
(#60). All of that needs one way to train that can be repeated: same config, code and data, same
result. It also needs a record of exactly what was trained and how it was scored.

## Decision

- **One command:** `python -m training.run --config <file>` runs train → evaluate → export as one
  MLflow run (via `training.tracking.start_run`, ADR 0027). `--evaluate <export>` scores an export
  again as a new run and writes nothing.
- **Config:** TOML (read by the standard library), one file per run in `training/configs/`, named
  `<task>-<model name>.toml`. Validated by Pydantic with `extra="forbid"`: unknown keys are errors.
  The `[model]` table is a union picked by `kind` (`tfidf-lr`, `transformer`). The seed is
  required. A Hugging Face model ID must come with a 40-character commit `revision`; a local
  folder needs none (that's how tests load a tiny model).
- **Determinism** (`training/reproducibility.py`): seed `random`, NumPy and torch; turn on
  `torch.use_deterministic_algorithms`, turn off cuDNN benchmarking, set
  `CUBLAS_WORKSPACE_CONFIG=:4096:8`. Batch order uses its own seeded generator. The transformer
  trainer reseeds torch before loading the model, because a new classification head is
  initialised randomly. The settings are tagged on the run and written to the manifest.
- **What "reproducible" means:**
  - **Baseline:** exactly equal. Same metrics, same `model.joblib` bytes. Checked on the tiny
    fixture and on the real data (validation macro-F1 0.5330 both times).
  - **Transformer:** logits within **1e-5** (absolute) between two runs, on CPU and on CUDA
    (RTX 3050), and identical predictions. Checked on a tiny local model; the GPU test is skipped
    without CUDA.
- **Evaluation:** accuracy, macro-F1 (the headline), per-class precision/recall/F1 and the
  confusion matrix, overall and per language. Computed from the confusion matrix in plain Python,
  and tested against hand-worked values and against scikit-learn.
- **Validation by default:** the split is a command-line choice, never a config key. `--split test`
  is explicit and tagged (`eval.split`), so test scores can't be used to pick between runs by
  accident.
- **Exports:** `artifacts/models/<task>/<run name>/` (gitignored), with `model/`, `config.toml`
  (byte for byte), `metrics.json` and `manifest.json` (run, git, data version, settings, SHA-256
  per file). It's never overwritten, and is uploaded to the MLflow run.
- **Formats:** the baseline goes to joblib (a pickle: training code loads only exports this project
  wrote; the API gets ONNX in #58). Transformers use `save_pretrained`: safetensors weights, no
  pickle.
- **Transformer loop:** plain PyTorch (AdamW, linear warmup then decay, gradient clipping), not the
  Hugging Face `Trainer`. Every step and every source of randomness is in one 46-line method.
- **Typing:** `training/pyrightconfig.json` stays strict, but turns off `reportMissingTypeStubs`
  and `reportUnknownMemberType`. scikit-learn and joblib ship no stubs, and the `Auto*` factories
  are untyped. Unknown values must still not reach our variables or arguments: they're cast to the
  library's base classes at the boundary.
- **Ruff:** `S311` (seeded `random`) and `S106` (`pad_token="<pad>"` read as a password) are off
  for `training/` and `tests/training/` only.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| YAML config | More surprises (PyYAML reads `no` as `False` and `1e-5` as a string); TOML is in the standard library |
| Hydra / OmegaConf | Overrides from the command line make the file no longer the whole truth; another dependency |
| Unknown keys ignored (Pydantic's default) | A misspelt key silently trains with the default |
| Hugging Face `Trainer` | Many settings, some randomness hidden in callbacks and defaults that change between versions |
| Test split selectable in the config | One forgotten line turns tuning into tuning on the test set |
| scikit-learn metrics in the code | Its signatures confuse pyright strict; the maths is a few lines, and tests compare against it |
| skops instead of joblib | Another dependency for files only training reads; ONNX (#58) is the real export |
| Seeding only in the command | Calling a trainer directly (tests, notebooks) wouldn't be reproducible |

## Consequences

- Importing `training.models` loads torch and transformers even for the baseline (about 1 GB of
  memory and a few seconds). Acceptable for training; the API never imports it.
- Deterministic algorithms can make some CUDA operations slower, or raise an error for an operation
  with no deterministic version. That's a visible error, not a silent difference.
- The tiny-model tests prove the loop is reproducible, not that it trains a good model: #57 does
  that on the real data.
- On the real data, the TF-IDF baseline scores validation macro-F1 0.533 (EN 0.515, ES 0.551):
  the number the transformer has to beat in #57.
