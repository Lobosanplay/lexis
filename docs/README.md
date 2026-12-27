# Lexis knowledge base

This folder is the project's technical memory. The rules are in [AGENTS.md §8](../AGENTS.md#8-knowledge-recording-rule-document-everything)
and are checked by `tests/contract/test_docs.py` (index, links, numbering, required sections).
Each folder has a `0000-template.md` to copy.

| Section | What lives there |
| --- | --- |
| [adr/](adr/) | Architecture Decision Records: what we decided, why, alternatives |
| [bugs/](bugs/) | Every bug: symptom, root cause, fix, regression test, prevention |
| [features/](features/) | How each feature/endpoint behaves, its contract and its limits |
| [concepts/](concepts/) | Learning notes: techniques explained the first time they're used |
| [models/](models/) | Model cards: data, metrics, limits, bias |
| [runbooks/](runbooks/) | Step-by-step operational procedures |
| [api/openapi.json](api/openapi.json) | The committed public API contract (generated; see ADR 0016) |
| [devlog/](devlog/) | Per-session log: done, learned, blocked, next |

## Index

### ADRs
- [0001: Initial technology stack](adr/0001-initial-technology-stack.md)
- [0002: Lint rule set, type-checking strictness and import-boundary enforcement](adr/0002-lint-rules-and-import-boundary.md)
- [0003: Testing conventions](adr/0003-testing-conventions.md)
- [0004: Git hooks with pre-commit, split by stage](adr/0004-git-hooks-and-stages.md)
- [0005: CI design (GitHub Actions)](adr/0005-ci-design.md)
- [0006: Local backing services with compose](adr/0006-local-backing-services.md)
- [0007: Settings policy (twelve-factor config with pydantic-settings)](adr/0007-settings-policy.md)
- [0008: Protect `main` with a repository ruleset kept as code](adr/0008-branch-protection-ruleset.md)
- [0009: App factory, settings on `app.state`, in-memory test client](adr/0009-app-factory-and-settings-injection.md)
- [0010: URL-path API versioning; probes at the root](adr/0010-api-versioning-and-probe-paths.md)
- [0011: Postgres and Redis client libraries (asyncpg, redis-py)](adr/0011-postgres-and-redis-clients.md)
- [0012: Integration tests run in CI against compose services](adr/0012-integration-tests-in-ci.md)
- [0013: Errors as RFC 9457 Problem Details with `code` and `request_id`](adr/0013-error-format-problem-details.md)
- [0014: Structured logging with structlog, one pipeline for all loggers](adr/0014-structured-logging.md)
- [0015: Input limits: body size middleware, shared TextBatch schema, limits from settings](adr/0015-input-limits.md)
- [0016: OpenAPI as a committed contract: snapshot, schema rules, operation IDs](adr/0016-openapi-contract-snapshot.md)
- [0017: Production container image: Debian slim base, uv multi-stage, non-root](adr/0017-container-image.md)
- [0018: Data access: async SQLAlchemy ORM, repositories, explicit commits, transactional tests](adr/0018-data-access-design.md)
- [0019: Schema migrations: Alembic inside the package, applied explicitly, checked by `/ready`](adr/0019-schema-migrations.md)
- [0020: API key format (prefix, public id, secret, checksum) and HMAC-SHA256 hashing with a pepper](adr/0020-api-key-format-and-hashing.md)
- [0021: Request authentication: a Bearer API key dependency on the `/v1` router](adr/0021-request-authentication.md)
- [0022: Admin API for keys: a shared admin token, unversioned `/admin` routes, keyset pagination](adr/0022-admin-api-for-keys.md)
- [0023: Rate limiting: a sliding-window counter in Redis, atomic in Lua, failing open](adr/0023-rate-limiting.md)
- [0024: Monthly quotas: usage events in Postgres as the truth, a Redis counter to enforce](adr/0024-monthly-quotas.md)
- [0025: Training environment: its own dependency groups, two torch builds, an enforced boundary](adr/0025-training-environment.md)
- [0026: Sentiment data: Cardiff's multilingual tweets, pinned, versioned by DVC with a local remote](adr/0026-sentiment-dataset.md)
- [0027: Experiment tracking: MLflow in compose (SQLite + served artifacts), one run naming convention](adr/0027-experiment-tracking.md)
- [0028: Training command: TOML config per run, seeded and deterministic, validation by default, versioned exports](adr/0028-training-command.md)

### Bugs
- [0001: `podman compose up --wait` prints `-1`; missing variables show a traceback](bugs/0001-podman-compose-wait-prints-minus-one.md)
- [0002: httpx logs every request's full URL (including query strings) at INFO](bugs/0002-httpx-logs-full-urls-with-query-strings.md)
- [0003: `RUN --mount=type=bind` can't read build-context files under rootless Podman on SELinux](bugs/0003-selinux-blocks-bind-mounts-in-podman-build.md)
- [0004: A settings validation error printed secret values (passwords, the pepper) in plain text](bugs/0004-settings-errors-print-secret-values.md)
- [0005: Access logs recorded `/me` instead of `/v1/me` for routes under a prefixed router](bugs/0005-access-log-route-misses-router-prefix.md)
- [0006: Coverage reported code after a database `await` as never executed](bugs/0006-coverage-misses-code-after-database-awaits.md)
- [0007: The test `db_session` expired objects on commit; the app's sessions don't](bugs/0007-test-session-expires-on-commit-unlike-the-app.md)
- [0008: Training CI failed to parse `training/pyrightconfig.json` and was missing ONNX deps](bugs/0008-training-ci-pyright-config-and-missing-onnx-deps.md)

### Features
- [Health (liveness) and readiness probes](features/health-and-readiness.md)
- [Error responses (Problem Details) and request IDs](features/errors.md)
- [Structured logging and request correlation](features/logging.md)
- [Input limits](features/input-limits.md)
- [API key authentication and `GET /v1/me`](features/authentication.md)
- [API key management (admin endpoints)](features/key-management.md)
- [Per-key rate limiting](features/rate-limiting.md)
- [Monthly quotas and usage recording](features/quotas-and-usage.md)
- [The training command (train, evaluate, export)](features/training-command.md)

### Concepts
- [uv, lockfiles, dependency groups and the src layout](concepts/uv-and-lockfiles.md)
- [Static typing and linting (ruff + pyright strict)](concepts/static-typing-and-linting.md)
- [TDD, the test pyramid, async tests and coverage](concepts/tdd-and-test-pyramid.md)
- [Git hooks, pre-commit and secret scanning](concepts/pre-commit-and-secret-scanning.md)
- [Continuous integration with GitHub Actions](concepts/continuous-integration.md)
- [Containers, compose, volumes, healthchecks and rootless Podman](concepts/containers-and-compose.md)
- [Twelve-factor configuration, typed settings and secrets](concepts/twelve-factor-config.md)
- [Branch protection and repository rulesets](concepts/branch-protection-and-rulesets.md)
- [Docs as code, ADRs and keeping documentation honest](concepts/docs-as-code-and-adrs.md)
- [ASGI, Uvicorn, FastAPI, the app factory and lifespan](concepts/asgi-and-app-factory.md)
- [Dependency injection in FastAPI](concepts/dependency-injection.md)
- [Liveness vs readiness probes](concepts/liveness-vs-readiness.md)
- [API error handling, RFC 9457 Problem Details and request IDs](concepts/error-handling-and-problem-details.md)
- [Structured logging (structlog, processors, stdlib integration)](concepts/structured-logging.md)
- [Request correlation with contextvars](concepts/contextvars-and-request-correlation.md)
- [Input validation and defensive limits](concepts/input-validation-and-defensive-limits.md)
- [API contracts, OpenAPI and schema snapshot testing](concepts/api-contracts-and-schema-snapshots.md)
- [Container images for Python (layers, caching, multi-stage, non-root, digests)](concepts/container-images-for-python.md)
- [ORMs, async sessions, the unit of work and repositories](concepts/orm-and-async-sessions.md)
- [Database connection pooling and timeouts](concepts/connection-pooling.md)
- [Isolating database tests with transactions and savepoints](concepts/database-test-isolation.md)
- [Schema migrations, drift, and changing a live database](concepts/schema-migrations.md)
- [Hashing passwords vs tokens, peppers, checksums and timing attacks](concepts/token-hashing-peppers-and-timing-attacks.md)
- [Authentication, bearer tokens and secure-by-default routing](concepts/authentication-and-bearer-tokens.md)
- [Keyset pagination and idempotent operations](concepts/pagination-and-idempotency.md)
- [Rate-limiting algorithms (and atomic Redis scripts)](concepts/rate-limiting-algorithms.md)
- [Counters vs event logs (and a cache you can rebuild)](concepts/counters-vs-event-logs.md)
- [PyTorch builds (CPU vs CUDA) and dependency isolation](concepts/pytorch-builds-and-dependency-isolation.md)
- [Data versioning with DVC](concepts/data-versioning-with-dvc.md)
- [Experiment tracking](concepts/experiment-tracking.md)
- [Reproducibility in machine learning](concepts/reproducibility-in-machine-learning.md)

### Data
- [Sentiment (EN + ES)](data/sentiment.md)

### Models
_None yet._

### Runbooks
- [A CI check failed](runbooks/ci-failures.md)
- [Local services (Postgres + Redis)](runbooks/local-services.md)
- [Kanban workflow (issue → branch → PR → squash)](runbooks/kanban-workflow.md)
- [Investigate a request from its request_id](runbooks/investigate-a-request.md)
- [Change the public API safely](runbooks/change-the-public-api.md)
- [Build and run the API image](runbooks/build-and-run-the-image.md)
- [Create, review, apply and roll back a database migration](runbooks/database-migrations.md)
- [Issue, list and revoke API keys](runbooks/issue-and-revoke-api-keys.md)
- [Set up the training environment](runbooks/set-up-the-training-environment.md)
- [Fetch and rebuild the training data](runbooks/fetch-and-rebuild-the-data.md)
- [Track experiments with MLflow](runbooks/track-experiments-with-mlflow.md)

### Devlog
- [2026-12-18: project kickoff](devlog/2026-12-18.md)
- [2026-12-19: issue #1, uv project init](devlog/2026-12-19.md) (also issue #2, ruff + pyright, issue #3, pytest + coverage, issue #4, pre-commit, issue #5, CI)
- [2026-12-20: issue #6, compose with Postgres + Redis](devlog/2026-12-20.md) (also issue #7, settings policy, issue #8, branch protection, issue #9, knowledge-base review, issue #21, app factory, issue #22, probes, issue #23, errors, issue #24, logging, issue #25, input limits, issue #26, OpenAPI contract, and issue #27, container image)
- [2026-12-22: issue #54, sentiment data with DVC](devlog/2026-12-22.md) (also issues #55 MLflow, #56 training command)
- [2026-12-21: move to an NTFS drive, M2 issues, issue #36, Dependabot and ghcr.io](devlog/2026-12-21.md) (also issues #37 database layer, #38 migrations, #39 API key format, #40 authentication, #41 admin endpoints, #42 rate limiting, #43 quotas, M3 issues, #53 training environment)
