# Feature: the training command

- **Milestone / Issue / PR:** M3 / #56 / (this PR)
- **Status:** shipped (training side; nothing here is served by the API)

## What it does

One command trains a model from a config file, scores it per language, and exports it to a
versioned folder, as one MLflow run. Running it again with the same config, code and data gives the
same numbers: exactly for the baseline, within 1e-5 on the logits for transformers.

## How it works

```mermaid
flowchart LR
    cfg[config TOML] --> load[load_config<br/>training/config.py]
    load --> seed[seed_everything<br/>training/reproducibility.py]
    seed --> run[start_run<br/>training/tracking.py]
    run --> train[train_model<br/>training/models/]
    train --> eval[evaluate<br/>training/evaluate.py]
    eval --> export[export folder<br/>training/run.py]
    export --> mlflow[(MLflow: metrics, tags, files)]
```

1. **Config** (`training/config.py`): TOML, validated by Pydantic, unknown keys rejected. The
   `[model]` table is picked by `kind` (`tfidf-lr` or `transformer`). Hub models must be pinned to
   a commit (`revision`); a local folder needs none.
2. **Seeds** (`training/reproducibility.py`): `random`, NumPy, torch (CPU and CUDA), deterministic
   algorithms on, cuDNN benchmarking off, `CUBLAS_WORKSPACE_CONFIG=:4096:8`. Batch order comes
   from its own seeded generator (`shuffled_batches`). The transformer trainer reseeds torch before
   loading, because a new classification head is initialised randomly.
3. **Train** (`training/models/`):
   - `tfidf-lr`: scikit-learn `TfidfVectorizer` + `LogisticRegression`, in one `fit`.
   - `transformer`: `AutoModelForSequenceClassification` and a plain PyTorch loop (AdamW, linear
     warmup then decay, gradient clipping), logging the mean loss per epoch as `train.loss`.
4. **Evaluate** (`training/evaluate.py`): accuracy, macro-F1, per-class precision/recall/F1 and the
   confusion matrix, overall and per language. Logged as `<split>.<scope>.<metric>`, e.g.
   `validation.es.macro_f1`.
5. **Export** (`training/run.py`): `artifacts/models/<task>/<run name>/`, uploaded to the run.

## Contract

```bash
uv run python -m training.run --config training/configs/sentiment-tfidf-lr.toml
uv run python -m training.run --config <file> --split test        # test set: only when asked
uv run python -m training.run --evaluate artifacts/models/sentiment/<run name> --split test
```

Output on success (exit 0):

```text
run cfff91eb…: validation macro-F1 0.5330
  en: macro-F1 0.5147 (n=324)
  es: macro-F1 0.5513 (n=324)
exported to …/artifacts/models/sentiment/sentiment-tfidf-lr-20261222-154654-afd9541-dirty
```

A bad config exits 1 with `config error: <file>: <field and reason>`.

The exported folder:

| File | Contents |
| --- | --- |
| `model/` | `model.joblib` (baseline), or `config.json`, `model.safetensors`, tokenizer files |
| `config.toml` | The config file, byte for byte |
| `metrics.json` | `{"split": ..., "report": {"overall": ..., "en": ..., "es": ...}}` |
| `manifest.json` | Run ID and name, git commit and dirty flag, data path and DVC version, split, device, deterministic settings, SHA-256 of every other file |

Run tags added on top of the #55 ones: `eval.split`, `device`, `determinism.*`, and
`lexis.evaluated_from` for `--evaluate`.

## Rules and limits

- The seed is required; no default.
- Only `validation` (default) or `test` can be scored; `train` can't.
- An existing export folder is never overwritten (checked before training starts).
- `--evaluate` writes nothing; it logs a new run.
- `model.joblib` is a pickle: only load folders this project wrote.
- Texts aren't logged; only counts and metrics.

## Configuration

- The config file (`training/configs/<task>-<model name>.toml`; a test checks the name and that
  every committed config is valid).
- `MLFLOW_TRACKING_URI` (default `http://127.0.0.1:5000`, ADR 0027).
- `--output-root` (default `artifacts/models`, gitignored).

## How to test it

```bash
podman compose --profile mlops up -d --wait          # the run tests use the real server
uv run pytest -m training -q                         # tiny data + a tiny local transformer
uv run python -m training.run --config training/configs/sentiment-tfidf-lr.toml   # twice:
cmp artifacts/models/sentiment/<first>/metrics.json artifacts/models/sentiment/<second>/metrics.json
```

## Known limitations / future work

- No transformer config is committed yet; the model is chosen in #57.
- The whole training set is padded to its longest text once (fine for tweets, wasteful for long
  documents).
- No mixed precision or gradient accumulation yet (#57, if the 6 GB GPU needs them).
- The baseline's joblib file is for training only; the API gets ONNX (#58).
- `artifacts/` grows with every run; delete old folders by hand (MLflow keeps a copy).
