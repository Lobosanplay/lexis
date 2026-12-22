# AGENTS.md: Lexis

> This is the working contract for any coding agent (and any human) contributing to Lexis.
> Read it fully before changing anything. If a rule here conflicts with a request, stop and ask.

## 1. Mission

Lexis is a production-grade **NLP inference platform**. It serves bilingual (English + Spanish)
text models behind one authenticated, observable HTTP API. It started as seven Jupyter
notebooks: sentiment, spam, offensive/hate speech, granular emotion, irony/sarcasm, news
category and summarization. Lexis retrains them reproducibly and runs them as a real service.

The project has **two equal goals**:

1. **Ship a credible backend**: auth, quotas, async jobs, migrations, observability, deploy.
2. **Teach the owner everything about it.** Every bug, decision, rule and feature is written
   down so the owner can explain any part of the system in an interview.

Goal 2 is not optional. Code without its documentation is an **unfinished task**.

## 2. Scope

In scope (see `ROADMAP.md` for order):

- FastAPI gateway: versioned `/v1` API, OpenAPI schema, typed error envelope.
- Hashed API keys, per-key quotas and rate limits, admin endpoints to issue and revoke keys.
- Sync classification endpoints and async batch jobs (Redis + arq).
- Reproducible training: DVC-versioned datasets, MLflow-tracked runs, ONNX export, model cards.
- Model registry and ONNX Runtime inference, with language detection that routes EN/ES.
- Generative summarization, async-only.
- OpenTelemetry traces, Prometheus metrics, Grafana dashboards, structured JSON logs.
- Evaluation reports and drift monitoring.
- A small React playground and usage dashboard in `web/`.
- Deployment to Fly.io.

Out of scope unless an ADR adds it: user accounts/OAuth, billing, GPU serving, LLM API
proxies, vector search/RAG, storing raw request text by default.

Do not expand scope silently. Propose new capabilities in an ADR first.

## 3. Technology (decided; see `docs/adr/0001-initial-technology-stack.md`)

| Area | Choice |
| --- | --- |
| Language | Python 3.13, managed with **uv** (lockfile committed) |
| API | FastAPI + Pydantic v2 |
| DB | PostgreSQL + SQLAlchemy 2 (async) + Alembic |
| Queue | Redis + arq |
| Inference | ONNX Runtime (CPU) |
| Training | PyTorch / Hugging Face Transformers / scikit-learn, kept **only** in the training dependency group |
| MLOps | MLflow (local tracking) + DVC (data versioning) |
| Observability | OpenTelemetry, Prometheus, Grafana, structlog JSON logs |
| Containers | `compose.yaml` run with **Podman** locally (must also work with Docker; CI uses Docker) |
| Deploy | Fly.io |
| Frontend | React + TypeScript + Vite in `web/` |
| Quality | ruff (lint + format), pyright strict, pytest, pre-commit |

Do not add a dependency without saying why in the PR, and in an ADR if it is architectural.
Before pinning a version, check that it actually exists. Never invent package APIs.

## 4. Repository layout (target; created in milestone order)

```text
lexis/
├── src/lexis/            # Runtime package (API, services, inference, workers)
│   ├── api/              # FastAPI routers, dependencies, error handlers
│   ├── core/             # Settings, logging, telemetry, security primitives
│   ├── db/               # SQLAlchemy engine, session, repositories, model registry, migrate CLI
│   ├── migrations/       # Alembic scripts, shipped in the package so the image can run them (ADR 0019)
│   ├── inference/        # Model registry, ONNX sessions, pre/post-processing
│   ├── jobs/             # arq worker + tasks
│   └── main.py
├── training/             # Training pipelines per task (never imported by src/lexis)
├── models/               # DVC-tracked exported artifacts + model cards (no binaries in git)
├── data/                 # DVC-tracked datasets (no raw data in git)
├── tests/                # unit/, integration/, contract/
├── web/                  # React playground + usage dashboard
├── infra/                # compose extras, Grafana dashboards, Prometheus config, Fly config
├── docs/                 # Knowledge base (see §8)
├── AGENTS.md  ROADMAP.md  README.md  CONTRIBUTING.md
```

Hard boundary: `src/lexis` must never import from `training/`, torch, or transformers.
The runtime only needs ONNX Runtime plus tokenizers.

## 5. Workflow: Kanban

1. Every `ROADMAP.md` checkbox becomes a **GitHub Issue** (labelled, with a milestone `M#`).
2. Work on a branch: `feat/<issue#>-short-name`, `fix/<issue#>-…`, `docs/…`, `chore/…`.
3. Open a PR that closes the issue (`Closes #N`) and fill in the PR template.
4. CI must be green. PRs are **squash-merged**; the **PR title becomes the commit on `main`**, so it must be
   a Conventional Commit. GitHub enforces this with the `protect-main` ruleset (ADR 0008,
   `.github/rulesets/main.json`); see `docs/runbooks/kanban-workflow.md`.
5. Tick the checkbox in `ROADMAP.md` in the same PR that completes it.
6. Create the issues for the next milestone when the current one is nearly done.

Agents must not push to `main`, force-push shared branches, merge PRs, delete branches,
create releases or change repo settings unless the owner explicitly asks for that action.

## 6. Engineering rules (mandatory)

- **Conventional Commits**: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`,
  `ci:`, `perf:`, `build:`, with an optional scope, e.g. `feat(auth): hash API keys with argon2`.
- **Tests first (TDD)**: write a failing test, then the code, then refactor. Every behaviour
  change ships with tests. The coverage gate for `src/lexis` is **≥ 85%**. Never weaken a test
  just to make it pass.
- **Strict typing and linting**: `ruff check`, `ruff format --check` and `pyright` (strict) must pass
  (training code: `pyright -p training`, ADR 0025).
  `# type: ignore` / `# noqa` need an inline reason.
- **Pre-commit hooks** must pass locally: ruff, format, secret scanning, trailing whitespace.
  Never use `--no-verify`. (Sole exception: proving CI can fail, on a throwaway draft PR, see ADR 0005.)
- **ADRs**: any architectural or hard-to-reverse choice gets `docs/adr/NNNN-title.md` *before*
  or *with* the implementation.
- **Configuration** (ADR 0007): every setting is a field on `lexis.core.settings.Settings`, read from
  `LEXIS_*` env vars, listed in `.env.example` with `[secret]`/`[config]` and a comment, and covered by a
  test. Never read `os.environ` directly. Secrets are `SecretStr`; call `.get_secret_value()` only where a
  driver needs it, never in logs. `.env` files are never committed (hook `forbid-env-files`).
- **Security**: never commit secrets, datasets or model binaries. API keys are stored only as
  HMAC hashes (ADR 0020, `lexis.auth.keys`); compare secrets with `hmac.compare_digest`, generate them with
  `secrets`, and keep them in `SecretStr`. Test values in code must look fake and low-entropy
  (`"x" * 32`), or gitleaks flags them. Do not log request text by default; log lengths and
  hashes instead. Validate and bound every input (max characters, max batch size).
- **Data access** (ADR 0018): queries live in repositories (`lexis.db.repository.Repository`), never in
  endpoints. Repositories may `flush()` but never commit; the code that changes data calls
  `await session.commit()` explicitly. Use `SessionDep` (one session per request). DB tests use the
  `db_session` fixture (rolled back after each test).
- **Schema changes** (ADR 0019): only through a reviewed migration in `src/lexis/migrations/versions/`
  with a working `downgrade()`; new model modules are imported in `lexis/db/models.py`. Never migrate on
  app startup. Follow `docs/runbooks/database-migrations.md`.
- **Authentication** (ADR 0021): every `/v1` route is authenticated by the router-level dependency;
  never add a public route under `/v1`. Endpoints that need the caller take `principal: PrincipalDep`.
  Routes declare full paths (`/v1/...`) and routers have **no `prefix`**, or access logs lose the
  template (bug 0005).
- **Admin routes** (ADR 0022): under `/admin`, on the admin router (`require_admin`), never under `/v1`.
  Never return or log a secret; issue and revoke keys through the API (runbook
  `docs/runbooks/issue-and-revoke-api-keys.md`), not by editing the database.
- **Training environment** (ADR 0025): training libraries go in the `training` group (torch in
  `torch-cuda`/`torch-cpu`, same pinned version), never in `[project].dependencies`; a new one is also
  added to ruff's `banned-api` and `BANNED_RUNTIME_MODULES` (a test keeps the two lists equal).
  Training tests live in `tests/training/` (collected only when torch is installed).
- **Training data** (ADR 0026): through DVC stages in `dvc.yaml`, pinned to an upstream revision with a
  SHA-256 per file and checked by `prepare`; never committed to git, never re-published. A new dataset
  needs a licence check, an ADR and a data card in `docs/data/`.
- **Experiment tracking** (ADR 0027): every training run starts with `training.tracking.start_run`
  (it names the run `<task>-<model>-<UTC time>-<commit>[-dirty]` and logs git, data version and config);
  never `mlflow.start_run` directly. Results that are kept (model cards) come from runs without `-dirty`.
  The MLflow image tag and the `mlflow-skinny` pin move together.
- **Training runs** (ADR 0028): only through `python -m training.run` with a config file in
  `training/configs/<task>-<model>.toml` (validated, unknown keys rejected, seed required, Hub models
  pinned to a commit). Score `validation` while developing; `--split test` only for the final number.
  Every trainer seeds itself and must reproduce in a test (exactly for the baseline, 1e-5 for
  transformers). Exports in `artifacts/` are never committed or overwritten.
- **Rate limiting** (ADR 0023): `/v1` is limited per key by the router-level `enforce_rate_limit`; keep it
  there. Redis state that must change atomically goes in one Lua script, never read-then-write from
  Python. Redis clients for request paths come from `connect_redis` (short timeouts, no retries).
- **Quotas** (ADR 0024): every endpoint that processes texts wraps the work in
  `async with quota.charge(texts=n)` (`quota: QuotaDep`) and documents `QUOTA_ERROR_RESPONSES`.
  `usage_events` is the source of truth; never update or delete its rows. Decisions that depend on
  time boundaries (rate-limit windows, quota months) take a `Clock` (`lexis.core.clock`) so tests can
  move time.
- **Public API contract** (ADR 0016): `docs/api/openapi.json` is committed; any schema change fails
  `tests/contract/test_openapi_snapshot.py` until regenerated. Every operation needs tags, a summary, a
  docstring, named responses and examples (`tests/contract/test_openapi_rules.py`). Follow
  `docs/runbooks/change-the-public-api.md`.
- **CI is the gate**: every PR must pass `lint`, `typecheck`, `test`, `compose`, `image`, `secrets` and the PR-title check
  (`.github/workflows/`). Reproduce failures with `docs/runbooks/ci-failures.md`. GitHub Actions are pinned
  by commit SHA; workflow changes must pass zizmor.
- **Honest reporting**: never claim something works without running it. Say exactly what was
  verified and what was not.

## 7. Teaching rule: no unexplained code

The owner wants to understand every line. For every change, the agent must:

1. **Before coding**: state the plan in plain language: what changes, why, and which
   alternatives were rejected.
2. **After coding**: explain each new file and each non-obvious block. What does it do, why
   this way, and what would break without it?
3. **Name the concepts** used (e.g. "dependency injection", "connection pooling",
   "idempotency key") and make sure each has a page in `docs/concepts/`. Create it if missing.
4. **Prefer small PRs** that can be read in one sitting over large ones.
5. If the owner asks "why?", the answer goes into the docs, not just the chat.

## 8. Knowledge-recording rule: document everything

`docs/` is the project's technical memory. It is reviewed in PRs like code.
**A task is not done until its docs are written.**

| Folder | When to write | Template |
| --- | --- | --- |
| `docs/bugs/NNNN-slug.md` | **Every** bug found, including during development and CI failures that took more than a trivial fix | `docs/bugs/0000-template.md` |
| `docs/features/slug.md` | Every user-visible feature or endpoint: behaviour, contract, limits, errors, how to test | `docs/features/0000-template.md` |
| `docs/adr/NNNN-slug.md` | Every architectural decision or rejected alternative worth remembering | `docs/adr/0000-template.md` |
| `docs/concepts/slug.md` | Every technique or concept introduced for the first time, explained for a learner | `docs/concepts/0000-template.md` |
| `docs/data/<dataset>.md` | Every dataset used for training: source, pinned revision, licence, sizes, known limits (the data card) | `docs/data/sentiment.md` |
| `docs/models/<task>.md` | Every trained model: data, metrics, limits, bias notes (the model card) | written in M3 |
| `docs/devlog/YYYY-MM-DD.md` | Each working session: what was done, learned, blocked, next | `docs/devlog/0000-template.md` |
| `docs/runbooks/slug.md` | Operational procedures: deploy, rotate keys, restore DB, roll back a model | `docs/runbooks/0000-template.md` |

Rules:

- **Bug records** must include: symptom (exact error/output), how to reproduce, **root cause**,
  the fix (with a link to the commit or PR), why the fix works, the **regression test** added, and
  how to prevent the bug class. "Fixed it" without a root cause is not acceptable.
- Number files sequentially (`0001`, `0002`, …). Never renumber, and never delete history.
  Mark an ADR as superseded instead.
- Link both ways: code comments may reference `docs/bugs/0007-…`, and docs link to the files and PRs.
- Update `docs/README.md` (the index) when adding a doc.
- Every PR must update the relevant docs or state why none apply (see the PR template checklist).
- Write for the owner six months from now: concrete, with commands and real error text.
- These rules are **tested** (`tests/contract/test_docs.py`): every doc indexed, relative links resolve,
  ADR/bug numbering sequential, bug records contain their required sections, ADRs have a status.
  Tests check structure, not truth, so review still matters.

## 9. Definition of Done

- [ ] Issue acceptance criteria met
- [ ] Tests written first and passing; coverage gate respected
- [ ] ruff, pyright and pre-commit clean
- [ ] Docs updated: feature, bug, ADR, concept and devlog as applicable
- [ ] `ROADMAP.md` checkbox ticked
- [ ] Changes explained to the owner (§7)

## 10. Commands

Added as each milestone lands. Expected shape:

```bash
uv sync                                  # install runtime + dev deps (available now)
uv sync --group training --group torch-cuda   # training stack, GPU torch (or --group torch-cpu); ADR 0025
uv run python -m training.env --require-gpu   # versions + device; fails without CUDA
uv run pytest -m training && uv run pyright -p training   # training tests and types (needs the group)
uv sync --group training --group torch-cuda --group data   # + DVC (ADR 0026)
uv run dvc pull || uv run dvc repro      # get the training data (runbook: fetch-and-rebuild-the-data)
podman compose --profile mlops up -d --wait   # + MLflow on http://127.0.0.1:5000 (runbook: track-experiments-with-mlflow)
uv run python -m training.run --config training/configs/sentiment-tfidf-lr.toml   # train, evaluate, export (ADR 0028)
uv run pytest --cov                      # tests + coverage gate (available now; run before every PR)
uv run pytest -m unit                    # one layer: unit | integration | contract
uv run pytest -m "not integration"      # no containers needed (what pre-push runs)
uv run ruff check . && uv run ruff format --check .   # (available now)
uv run pyright                                         # (available now; needs Node, auto-downloaded)
uv run pre-commit install               # once per clone (available now)
uv run pre-commit run --all-files        # (available now)
uv run pre-commit run --hook-stage pre-push --all-files   # pyright + pytest --cov
cp .env.example .env                     # once; set local passwords
podman compose up -d --wait              # postgres + redis (available now; see docs/runbooks/local-services.md)
uv run python -m lexis.db.migrate upgrade   # apply migrations (also: current, downgrade -1; ADR 0019)
uv run alembic revision --autogenerate --rev-id 000N -m "..."   # draft a migration, then review it
uv run alembic check                    # models and migrations agree
scripts/check-gitleaks-rule.sh <path-to-gitleaks>   # gitleaks reports a generated Lexis key (ADR 0020)
uv run uvicorn --factory lexis.main:create_app --reload   # API (available now; ADR 0009)
podman compose --profile app up -d --wait --build && scripts/smoke-image.sh podman   # API image (ADR 0017)
uv run python scripts/export_openapi.py  # regenerate docs/api/openapi.json after an intended API change (ADR 0016)
```
