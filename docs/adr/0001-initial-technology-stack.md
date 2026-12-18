# 0001: Initial technology stack

- **Status:** accepted
- **Date:** 2026-12-18
- **Issue/PR:** kickoff (before issues existed)

## Context

Lexis turns seven NLP notebooks into a production inference service. It has two goals: show
backend/MLOps depth for a backend-focused portfolio, and teach the owner the full system. Hosting
must be cheap (CPU only), and models must handle English and Spanish.

## Decision

| Area | Choice | Main reason |
| --- | --- | --- |
| Language/tooling | Python 3.13 + uv | Modern, fast, lockfile-based; one tool for venv, deps and scripts |
| API | FastAPI + Pydantic v2 | Owner already knows it (aurora-reader-api); first-class OpenAPI |
| Database | PostgreSQL + SQLAlchemy 2 async + Alembic | Industry standard; migrations learned hands-on |
| Queue | Redis + arq | Async-native and small enough to understand completely; Redis is also used for rate limits |
| Inference | ONNX Runtime (CPU) | Fast CPU inference, small images, no torch in runtime |
| Training | PyTorch/Transformers/sklearn in an isolated dependency group | Keeps the runtime image lean |
| Experiment tracking | MLflow (local) + DVC | Standard MLOps pair: runs/metrics/models + data versioning |
| Models | Retrained reproducibly, EN + ES | Notebook artifacts are not reproducible; bilingual is a LatAm differentiator |
| Auth | Hashed API keys + per-key quotas/rate limits | How real inference APIs work; accounts are out of scope |
| Observability | OpenTelemetry + Prometheus + Grafana + structlog | Vendor-neutral, full traces/metrics/logs story |
| Containers | `compose.yaml` run with Podman (Docker-compatible) | Podman is installed on the dev machine; CI uses Docker |
| Deploy | Fly.io | Cheap small machines, container-native |
| UI | React + TS playground in `web/` (same repo) | Demo for recruiters without splitting repos |
| Process | Kanban, Conventional Commits, squash PRs, TDD, ≥85% coverage, pyright strict, pre-commit, ADRs | Professional habits plus a learning record |

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| pip/venv or Poetry | uv is faster and now the common default; worth learning |
| Litestar | Less ecosystem material; FastAPI lets effort go into the new topics |
| Serving PyTorch directly | Heavy images, slow on CPU |
| Triton/BentoML | Too much infrastructure for a CPU demo; ONNX Runtime covers it |
| Celery | Heavier and sync-first; arq fits async FastAPI |
| SQLModel / raw asyncpg | SQLAlchemy 2 is what most job postings ask for |
| User accounts + JWT/OAuth | Scope creep; API keys match the product |
| Railway / VPS | Fly.io balances cost and simplicity; a VPS can come later as a learning exercise |
| Separate frontend repo | Extra coordination for a small UI |

## Consequences

- Two dependency worlds (runtime vs training), so the import boundary must be enforced (AGENTS.md §4).
- ONNX export needs parity tests for every model.
- Seq2seq summarization in ONNX is the hardest technical risk (M7).
- Running the full stack locally (Postgres, Redis, MLflow, Grafana…) needs memory; compose profiles will be used.
- Every later change to these choices requires a new ADR that supersedes the relevant row.
