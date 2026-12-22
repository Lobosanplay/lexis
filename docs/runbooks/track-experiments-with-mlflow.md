# Runbook: track experiments with MLflow

## When to use this

- Before any training run (#56 onwards): runs are logged to the local MLflow server.
- To compare runs, or to find which code and data produced a result.
- To back up or reset the experiment history.

## Before you start

- The training stack: `uv sync --group training --group torch-cuda --group data`.
- `.env` exists (`cp .env.example .env`). MLflow doesn't use it, but compose reads the whole file
  and stops if the other services' variables are missing.

## Steps

1. **Start the server** (about 375 MB of memory while idle):

   ```bash
   podman compose --profile mlops up -d --wait
   ```

   This also starts Postgres and Redis. To start MLflow alone, add `mlflow` at the end.
   The UI is at http://127.0.0.1:5000.

2. **Log a run from training code.** Always through `training.tracking.start_run`; it names and
   tags the run and logs the config:

   ```python
   import mlflow
   from training import tracking

   config = {"model": {"name": "tfidf-lr", "c": 1.0}, "seed": 13}
   with tracking.start_run(
       task="sentiment", model="tfidf-lr", config=config, data="data/prepared/sentiment"
   ):
       mlflow.log_metric("macro_f1", 0.71)
       mlflow.log_dict({"labels": ["negative", "neutral", "positive"]}, "labels.json")
   ```

   A run named `sentiment-tfidf-lr-20261222-143005-4176c6c-dirty` came from uncommitted code.
   Commit, then rerun anything you want to keep.

3. **Compare runs.** In the UI, open the experiment (`sentiment`), select runs, and click
   *Compare*. Filter by tag, for example ``tags.`git.dirty` = 'false'``, or by param, for example
   ``params.`model.name` = 'xlmr'`` (backticks around names with dots). In code:

   ```python
   mlflow.search_runs(
       experiment_names=["sentiment"],
       filter_string="tags.`git.dirty` = 'false'",
       order_by=["metrics.macro_f1 DESC"],
   )
   ```

4. **Reproduce a run:** check out its `git.commit` tag. `data.version` must equal the hash in that
   commit's `dvc.lock`; `uv run dvc pull` fetches the data. Then rerun with the run's
   `config.json` artifact.

## Verify

```bash
podman ps --format '{{.Names}} {{.Status}}' | grep mlflow    # "(healthy)"
curl -s http://127.0.0.1:5000/health                         # OK
MLFLOW_DISABLE_AGENT_HINT=1 uv run pytest tests/training/test_tracking_server.py -q
```

## Back up and reset

The history lives in the `lexis_mlflowdata` volume (SQLite database + artifacts).

```bash
# Back up (stop the server first so SQLite is consistent)
podman compose --profile mlops stop mlflow
podman volume export lexis_mlflowdata -o ~/mlflow-backup-$(date +%F).tar
podman compose --profile mlops start mlflow

# Reset: deletes every run
podman compose --profile mlops rm -sf mlflow && podman volume rm lexis_mlflowdata
```

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Failed: no MLflow server at http://127.0.0.1:5000` in tests | Server not running | Step 1 |
| `ConnectionRefusedError` / `Max retries exceeded` from training code | Same, or a different `MLFLOW_TRACKING_URI` | Step 1; `echo $MLFLOW_TRACKING_URI` |
| `TrackingError: ... must be a lowercase slug` | Task or model name like `TFIDF_LR` | Use `tfidf-lr` |
| `TrackingError: data/... is not an output in dvc.lock` | Data path misspelled, or never built | `uv run dvc repro`; use the `outs` path from `dvc.yaml` |
| HTTP 403 "Invalid Host header" | Reaching the server by a name not in `--allowed-hosts` | Use `127.0.0.1:5000`, or add the name in `compose.yaml` |
| `compose down` fails with "has dependent containers" | A stopped `api` container from the `app` profile still exists | `podman compose --profile app --profile mlops down` (a "no such container" line for `lexis_api_1` is harmless) |
| An INFO line about a "trace-instrumentation skill" on import | MLflow 3.18's hint for AI coding agents | Harmless; `MLFLOW_DISABLE_AGENT_HINT=1` hides it |

## Related

- [ADR 0027](../adr/0027-experiment-tracking.md) · [Concept: experiment tracking](../concepts/experiment-tracking.md)
- [Fetch and rebuild the training data](fetch-and-rebuild-the-data.md)
