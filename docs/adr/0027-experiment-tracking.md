# 0027: Experiment tracking: MLflow in compose (SQLite + served artifacts), one run naming convention

- **Status:** accepted
- **Date:** 2026-12-22
- **Issue/PR:** #55

## Context

M3 trains and compares models (#56–#59). Each run must be traceable afterwards: which code, which
data, which config produced which metrics and files. ADR 0001 chose MLflow for this; ADR 0006 put
later services behind compose profiles. The API must never need the tracking server.

## Decision

- **Server:** `ghcr.io/mlflow/mlflow:v3.18.1`, pinned by tag *and* digest, as the compose service
  `mlflow` in its own profile **`mlops`** (the name from issue #55; ADR 0006 sketched it as
  `mlflow`). It listens on `127.0.0.1:5000` only, has a Python healthcheck (no curl in the image),
  `--allowed-hosts` against DNS rebinding, and the API's hardening (read-only root, no
  capabilities, `no-new-privileges`). It runs as root: a fresh named volume is root-owned in both
  Docker and Podman.
- **Storage:** SQLite for runs and metrics, plus an artifacts folder, both in the `mlflowdata`
  volume. `--serve-artifacts`: clients upload files over HTTP, so training code never needs a path
  on the server's disk and works unchanged against a remote server.
- **Job workers off** (`MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false`). They serve MLflow's GenAI
  features, which Lexis doesn't use. With them on, the container took about 1 GB in eight
  processes and sat at its memory limit; without them, about 375 MB, so the limit is 512 MB.
- **Client:** `mlflow-skinny==3.18.1` in the `training` group (the client without the server),
  exactly the server's version (a contract test checks they match). 3.18.2 and 3.19.0 were under
  7 days old. MLflow ships patches for several older lines on the same day, so "newest" is
  judged by version number, not upload date.
- **Convention, enforced by `training.tracking.start_run`:**
  - one experiment per task (`sentiment`);
  - run name `<task>-<model>-<UTC yyyymmdd-hhmmss>-<short commit>`, plus `-dirty` when the
    checkout has modified or untracked files; task and model are lowercase slugs (≤ 40 chars);
    there is no free-text name;
  - tags `lexis.task`, `lexis.model`, `git.commit`, `git.dirty`, `data.path` and `data.version`
    (the output's DVC hash, read from `dvc.lock`, so DVC isn't needed at run time);
  - the full config as flattened params (`model.lr`) and as `config.json`;
  - an exception inside the run marks it `FAILED`.
- **Dirty runs are allowed, but labelled.** Experimenting needs uncommitted changes; results meant
  to be kept (model cards, #60) come from runs without `-dirty`.
- **Address:** `MLFLOW_TRACKING_URI`, default `http://127.0.0.1:5000`. It isn't in
  `lexis.Settings`: the API never reads it.
- **Tests:** unit tests for names, git state, data version and config flattening; integration tests
  against the real server (a run with params, metrics, an artifact and tags; a failed run; one
  experiment per task). The `training (cpu)` CI job starts the server with Docker. Without a
  server, those tests fail with the start command instead of skipping.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| An `mlflow` database in the API's Postgres | Needs the larger `-full` image (drivers), and ties experiment history to the API's database, its backups and migrations |
| Local store without a server (`./mlruns` files, or SQLite, MLflow's newer default) | No UI unless one is started anyway; history scattered per checkout; artifacts by local path |
| Artifacts written straight to a shared path (`--default-artifact-root` without serving) | The client would need the server's filesystem; breaks as soon as the server isn't local |
| Full `mlflow` package on the client | Pulls in the server and its dependencies; `mlflow-skinny` is enough to log |
| Free-text run names | Unsortable and they don't say which code ran; MLflow's random adjective-animal names even less |
| Refusing dirty runs | Blocks every quick experiment; a label gives the same traceability |
| Skipping the server tests when there's no server | The acceptance criterion would silently stop being checked |

## Consequences

- Starting MLflow is one command: `podman compose --profile mlops up -d --wait`. It uses about
  375 MB while idle.
- Experiment history lives in a Podman volume. `podman compose down -v` deletes it; the runbook
  shows how to back it up.
- Upgrading MLflow means changing the image tag and digest *and* the client pin together.
- Some transitive packages of `mlflow-skinny` were under 7 days old when locked: databricks-sdk,
  google-auth, opentelemetry-proto, opentelemetry-sdk, opentelemetry-semantic-conventions,
  python-multipart.
- Test experiments are deleted after each test, but MLflow only soft-deletes them, so they stay in
  the local database.
