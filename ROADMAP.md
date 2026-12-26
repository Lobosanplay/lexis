# Roadmap

Milestones are worked Kanban-style. Each checkbox becomes a GitHub Issue (see `AGENTS.md` §5).
Every item's Definition of Done includes its documentation (`AGENTS.md` §8–9).

> Status: M0, M1 and M2 complete · **M3 – Training pipeline** (in progress)

## M0: Project setup

- [x] Init uv project (Python 3.13, `src/` layout, `pyproject.toml`, `uv.lock`)
- [x] ruff (lint + format) and pyright strict configured
- [x] pytest + pytest-asyncio + coverage (gate ≥ 85%) with a sample test
- [x] pre-commit hooks: ruff, format, gitleaks secret scan, whitespace/EOF
- [x] GitHub Actions CI: lint, typecheck, test on PRs and `main`
- [x] `compose.yaml` with Postgres + Redis, verified with Podman
- [x] `.env.example` + settings policy (no secrets in git)
- [x] Issue/PR templates with the docs checklist; labels; branch protection on `main`
- [x] Docs skeleton verified: templates, index, first devlog, ADR 0001 (reviewed after M0, rules now tested)

## M1: API skeleton

- [x] FastAPI app factory + wire `Settings` (class added in #7) with a cached `get_settings()`
- [x] `/v1` router, `GET /health` (liveness) and `GET /ready` (dependency readiness); probes at the root (ADR 0010)
- [x] Error envelope + exception handlers: RFC 9457 Problem Details with `code` and `request_id` (ADR 0013)
- [x] structlog JSON logging with request IDs, access log, no request text logged (ADR 0014)
- [x] Input limits: characters per text, texts per request, body size (413) (ADR 0015)
- [x] OpenAPI metadata, examples, committed snapshot + contract tests (ADR 0016)
- [x] Containerfile (multi-stage, non-root, digest-pinned) + compose `app` profile + CI build/smoke/scan (ADR 0017)

## M2: Data layer, auth & quotas

- [x] Async SQLAlchemy 2 engine/session + repository pattern, transactional test database (ADR 0018)
- [x] Alembic migrations; schema: `api_keys`, `usage_events` (ADR 0019)
- [x] API keys: prefix + secret + checksum, stored as HMAC-SHA256 with a pepper (ADR 0020)
- [x] Auth dependency: `Authorization: Bearer lx_…` → key principal, `GET /v1/me` (ADR 0021)
- [x] Admin endpoints: create / list / revoke keys (admin token, ADR 0022)
- [x] Rate limiting per key in Redis (sliding window) with `429` + `Retry-After` (ADR 0023)
- [x] Monthly quotas per key + usage recording (ADR 0024)
- [x] Integration tests with real Postgres/Redis (compose, in CI since ADR 0012)

## M3: Training pipeline (first model: sentiment)

- [x] `training/` dependency group (torch, transformers, datasets, sklearn) isolated from runtime (ADR 0025)
- [x] DVC init + remote; EN and ES sentiment datasets pinned with licences recorded (ADR 0026)
- [x] MLflow local tracking server in compose; run naming convention (ADR 0027)
- [x] Baseline (TF-IDF + logistic regression) vs multilingual transformer (small, e.g. mDeBERTa/XLM-R) (ADR 0029)
- [x] Reproducible `train → evaluate → export` command (seeded, config file per run) (ADR 0028)
- [ ] ONNX export + parity test (ONNX vs PyTorch outputs within tolerance)
- [ ] Optional dynamic quantization (int8); latency/size/accuracy trade-off recorded
- [ ] Model card template + sentiment model card (`docs/models/sentiment.md`)

## M4: Inference engine & registry

- [ ] Model registry manifest (task, version, languages, labels, artifact hash)
- [ ] ONNX Runtime session pool loaded at startup; tokenizer loading
- [ ] Language detection (EN/ES) and per-language routing or a multilingual model
- [ ] `GET /v1/models` and `POST /v1/classify/{task}` (batch of texts)
- [ ] Response includes the model version, label scores and latency
- [ ] Sentiment live end-to-end; load test baseline (locust/k6) recorded
- [ ] Property-based API tests generated from the schema (Schemathesis), deferred from #26

## M5: Remaining classifiers

- [ ] Spam (EN/ES)
- [ ] Offensive / hate speech (EN/ES); bias and fairness notes in the model card
- [ ] Granular emotion (multi-label)
- [ ] Irony / sarcasm
- [ ] News category
- [ ] `POST /v1/analyze` runs several tasks on one text

## M6: Async batch jobs

- [ ] arq worker service in compose
- [ ] `POST /v1/jobs` (large batches), `GET /v1/jobs/{id}`, results with TTL
- [ ] Idempotency keys on job creation
- [ ] Retries, timeouts, dead-letter handling, cancellation
- [ ] Optional signed webhook on completion (HMAC)

## M7: Summarization

- [ ] Small multilingual seq2seq model (e.g. mT5-small or a distilled model), fine-tuned/evaluated (ROUGE)
- [ ] ONNX seq2seq export (encoder/decoder) + generation loop
- [ ] Async-only `summarize` task through jobs, with length limits

## M8: Observability

- [ ] OpenTelemetry tracing (FastAPI, SQLAlchemy, Redis, inference spans)
- [ ] Prometheus metrics: request rate/latency/errors, per-model inference latency, queue depth
- [ ] Grafana + Prometheus + Tempo/Jaeger in compose; dashboards as code in `infra/`
- [ ] Alerts defined (error rate, p95 latency, queue backlog)
- [ ] `GET /v1/usage` per key

## M9: Evaluation & drift

- [ ] Scheduled offline eval against holdout sets; reports stored
- [ ] Prediction distribution + input stats monitoring (no raw text) and drift metrics
- [ ] Model promotion/rollback procedure (runbook) via registry versions

## M10: Web playground & dashboard

- [ ] `web/`: React + TS + Vite, typed client generated from OpenAPI
- [ ] Breaking-change check on the OpenAPI snapshot in CI (oasdiff), deferred from #26
- [ ] Playground: pick task, enter EN/ES text, see scores and latency
- [ ] Usage dashboard: requests, quota, latency per model
- [ ] Demo key flow with strict limits

## M11: Deploy & v1.0

- [ ] Fly.io apps: API, worker, Postgres, Redis (Upstash or Fly); secrets set
- [ ] Model artifacts delivered to the image/volume (decided in an ADR)
- [ ] CD on tag; migrations run on release
- [ ] Backups + restore runbook tested
- [ ] Public README with architecture diagram, live demo link, benchmarks
- [ ] Tag `v1.0.0` + CHANGELOG
