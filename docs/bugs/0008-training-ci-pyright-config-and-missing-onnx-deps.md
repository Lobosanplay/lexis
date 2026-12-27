# 0008: Training CI failed to parse `training/pyrightconfig.json` and was missing ONNX deps

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-26 · **Date fixed:** 2026-12-26
- **Severity:** high (the `training (cpu)` CI job could not pass)
- **Area:** training / ci
- **Issue/PR:** #58
- **Resolution:** fixed
- **Fix commit:** see PR for #58

## Symptom

The `training (cpu)` GitHub Actions job failed on `uv run --frozen --no-sync pyright -p training`:

```text
Config file "/home/runner/work/lexis/lexis/training/pyrightconfig.json" could not be parsed. Verify that format is correct.
/home/runner/work/lexis/lexis/training/config.py:26:6 - error: Import "training.tracking" could not be resolved (reportMissingImports)
...
34 errors, 0 warnings, 0 informations
```

The same job had no `onnxruntime` or `skl2onnx` installed, and `tests/training/test_onnx.py`
pointed at `data/prepared/sentiment` (DVC data that is not checked out in CI).

## How to reproduce

```bash
python -c "import json; json.load(open('training/pyrightconfig.json'))"
# json.decoder.JSONDecodeError: Extra data: line 18 column 2
uv run --frozen --no-sync pyright -p training
```

On a clean checkout without the local venv extras: `uv sync --locked --group training --group torch-cpu`
does not install `onnxruntime` or `skl2onnx`, so `training/onnx.py` cannot be imported.

## Root cause

Three separate bugs were introduced together in the ONNX export branch:

1. `training/pyrightconfig.json` closed the JSON object with `}` and then appended two keys
   (`reportConstantRedefinition`, `reportUnknownArgumentType`) after the brace. Pyright could not
   parse the file, so it discarded `extraPaths`, `venvPath` and the other settings; every
   `training.*` import then looked unresolvable.
2. `onnxruntime` and `skl2onnx` were installed only in the local `.venv` (via `uv pip install`),
   never added to the `training` dependency group in `pyproject.toml` / `uv.lock`. The CI training
   environment syncs from the lockfile, so the imports would fail there.
3. `training/onnx.py` shadowed the third-party `onnx` package during pyright analysis: the training
   pyright config's project root is `training/`, and the search path includes it before
   `site-packages`, so `import onnx` resolved to `training/onnx.py` itself and reported
   `ModelProto`/`save_model` as unknown attributes.

The branch's ONNX code also had unresolved type errors once the config parses (`ModelConfig` passed
where `TfidfLrConfig`/`TransformerConfig` was expected, untyped `skl2onnx`, `onnx.save` instead of
`onnx.save_model`, no `convert_transformers` in `onnxmltools`, and tests that accepted exit code 1).

## Fix

- Rewrote `training/pyrightconfig.json` as valid JSON (the two extra report settings were dropped;
  the code now passes the strict config without relaxing it).
- Renamed `training/onnx.py` → `training/onnx_export.py` so it no longer shadows `onnx`, and updated
  the CLI usage and tests.
- Narrowed `config.model` with `isinstance` before training, switched to `onnx.save_model`, replaced
  the nonexistent `onnxmltools.convert_transformers` with `torch.onnx.export`, and tokenized inputs
  for the transformer parity check (retraining on the same `train` split as export).
- Added `onnxruntime` and `skl2onnx` to the `training` group in `pyproject.toml` and regenerated
  `uv.lock`.
- Fixed `tests/training/test_onnx.py` to use the `tiny_data`/`tiny_pretrained` fixtures and real
  TOML (previously `revision = None` and `/tmp/pretrained` made transformer tests pass via exit code 1),
  and tightened the assertions to expect exit code 0.

## Regression test

`tests/training/test_onnx.py` — the whole file now exercises real export and parity, including the
transformer parity check (max abs logit diff < 1e-5). `tests/contract/test_docs.py` keeps this record
well-formed and indexed.

## Prevention

- Keep `pyproject.toml`/`uv.lock` in sync (`uv lock --check`) and install training tests from a clean
  lockfile environment, not a hand-patched `.venv`.
- Never put a module on the training import path with the same name as a third-party package it imports.
- Validate JSON config files in CI (`pre-commit` check-json or a parse test).
- Do not let tests accept `exit code 1`; assert success so broken exports fail loudly.

## Lessons / concepts

- [Static typing and linting](../concepts/static-typing-and-linting.md)
- [PyTorch builds and dependency isolation](../concepts/pytorch-builds-and-dependency-isolation.md)
