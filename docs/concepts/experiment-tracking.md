# Concept: experiment tracking

- **First used in:** issue #55 · `training/tracking.py`, the compose `mlflow` service, ADR 0027

## In one sentence

Every training run is recorded with everything needed to explain or repeat it (code version, data
version, config, metrics and output files), in one place where runs can be searched and compared.

## The problem it solves

- "Which settings gave the 0.74?" A notebook cell overwritten, a terminal scrolled away: gone.
- Two runs look different, but was it the learning rate, the data, or a code change nobody
  committed?
- A model card (#60) must state exactly what produced the model. Memory isn't evidence.

## How it works

MLflow's model has four parts:

| Part | What it is | In Lexis |
| --- | --- | --- |
| **Experiment** | A folder of comparable runs | One per task: `sentiment` |
| **Run** | One execution of training code | `sentiment-xlmr-20261222-143005-4176c6c` |
| **Params / tags** | Inputs: strings, set once | Config (`model.lr`); `git.commit`, `data.version` |
| **Metrics / artifacts** | Outputs: numbers over steps; files | `macro_f1`; `config.json`, later the ONNX model |

```text
training code ──(HTTP: log params, metrics)──▶ MLflow server ──▶ SQLite (runs, metrics)
     │                                              │
     └──(HTTP: upload files, --serve-artifacts)─────┴──▶ artifacts folder
                                      both in the `mlflowdata` volume
```

**Provenance** is what makes a run trustworthy. The *code* is the commit, plus whether there were
uncommitted changes (`git.dirty`): a commit alone lies if the working tree differed. The *data* is
the DVC hash from `dvc.lock`, and the *settings* are the full config. With those three, a run can
be repeated.

**Naming** matters because the list of runs is the first thing you read. MLflow's random names say
nothing. `task-model-time-commit[-dirty]` sorts by time, and shows what ran and from which code.

## How Lexis uses it

- `training.tracking.start_run(task=, model=, config=, data=)`: the only way to start a run. It
  sets the name, tags and config, and marks the run `FAILED` if the code raises.
- The server is the compose `mlops` profile on `127.0.0.1:5000`; the API never depends on it.
- [Runbook](../runbooks/track-experiments-with-mlflow.md) · [ADR 0027](../adr/0027-experiment-tracking.md)

## Pitfalls

- **Logging only the "interesting" params:** the one you left out is the one that mattered. Log the
  whole config.
- **Comparing runs on different data:** filter by `data.version` first.
- **Trusting a dirty run:** fine for exploring, not for a result you publish.
- **Logging to a local `./mlruns` by accident:** without a tracking URI, MLflow writes locally and
  the runs never reach the server. `start_run` always sets the URI.
- **Metrics on the test set during tuning:** tracking makes it easy to pick the best of 50 runs by
  test score. That's tuning on the test set. Select on validation; report test once.

## Interview check

- *Params vs tags vs metrics?* Params are inputs fixed for the run, tags are labels you can filter
  by (and change later), metrics are numeric outputs, possibly per step.
- *How would you reproduce a run from six months ago?* Check out `git.commit`, `dvc pull` the data
  with `data.version`, and rerun with `config.json`.

## Further reading

- MLflow, "Tracking": https://mlflow.org/docs/latest/ml/tracking/
