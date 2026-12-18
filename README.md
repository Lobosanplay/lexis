# Lexis

Bilingual (English + Spanish) **NLP inference platform**: reproducibly trained models served
through an authenticated, rate-limited, observable FastAPI service with async batch jobs.

Tasks: sentiment · spam · offensive/hate speech · granular emotion · irony/sarcasm ·
news category · summarization.

> Status: **planning / M0**. Nothing is deployed yet. See [ROADMAP.md](ROADMAP.md).

## Stack

Python 3.13 · uv · FastAPI · Pydantic v2 · PostgreSQL · SQLAlchemy 2 · Alembic · Redis · arq ·
ONNX Runtime · PyTorch/Transformers (training only) · MLflow · DVC · OpenTelemetry · Prometheus ·
Grafana · Podman/Docker Compose · Fly.io · React + TypeScript (playground)

## Documentation

- [AGENTS.md](AGENTS.md): rules, workflow, Definition of Done
- [ROADMAP.md](ROADMAP.md): milestones
- [docs/](docs/README.md): ADRs, bug records, features, concepts, model cards, devlog

## License

[MIT](LICENSE)
