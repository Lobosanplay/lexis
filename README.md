# Lexis

[![CI](https://github.com/Lobosanplay/lexis/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Lobosanplay/lexis/actions/workflows/ci.yml)

Bilingual (English + Spanish) **NLP inference platform**: reproducibly trained models served
through an authenticated, rate-limited, observable FastAPI service with async batch jobs.

Tasks: sentiment · spam · offensive/hate speech · granular emotion · irony/sarcasm ·
news category · summarization.

> Status: **planning / M0**. Nothing is deployed yet. See [ROADMAP.md](ROADMAP.md).

## Stack

Python 3.13 · uv · FastAPI · Pydantic v2 · PostgreSQL · SQLAlchemy 2 · Alembic · Redis · arq ·
ONNX Runtime · PyTorch/Transformers (training only) · MLflow · DVC · OpenTelemetry · Prometheus ·
Grafana · Podman/Docker Compose · Fly.io · React + TypeScript (playground)

## Development

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.13 itself) and Podman with
podman-compose (or Docker with Compose v2) for local services.

```bash
uv sync                    # create .venv with runtime + dev dependencies
uv run pre-commit install  # once per clone: commit, commit-msg and pre-push hooks
cp .env.example .env       # then set local passwords (docs/runbooks/local-services.md)
podman compose up -d --wait   # Postgres 18 + Redis 8 on 127.0.0.1
uv run uvicorn --factory lexis.main:create_app --reload   # API on http://127.0.0.1:8000/docs
uv sync --group training --group torch-cuda   # ML training stack (or torch-cpu without a GPU)
uv run python -c "import lexis; print(lexis.__version__)"
uv run ruff check . && uv run ruff format --check .   # lint + format
uv run pyright                                         # strict type check
uv run pytest --cov                                    # tests + coverage gate (≥85%)
```

## Documentation

- [AGENTS.md](AGENTS.md): rules, workflow, Definition of Done
- [ROADMAP.md](ROADMAP.md): milestones
- [docs/](docs/README.md): ADRs, bug records, features, concepts, model cards, devlog

## License

[MIT](LICENSE)
