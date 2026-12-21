"""Application factory (ADR 0009).

Run locally (from the repo root, so `.env` is found):

    uv run uvicorn --factory lexis.main:create_app --reload

`--factory` tells Uvicorn to call `create_app()` itself. Importing this module builds
nothing and reads no settings.
"""

import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lexis import __version__
from lexis.api import admin_keys, probes, v1
from lexis.api.access_log import AccessLogMiddleware
from lexis.api.body_limit import BodySizeLimitMiddleware
from lexis.api.errors import APP_ERROR_RESPONSES, problem_aware_openapi, register_error_handlers
from lexis.api.limits import document_limits
from lexis.api.metadata import DESCRIPTION, EXTERNAL_DOCS, LICENSE, TAGS, operation_id
from lexis.api.request_id import RequestIDMiddleware
from lexis.core.checks import PostgresCheck, RedisCheck, SchemaCheck
from lexis.core.logging import configure_logging
from lexis.core.readiness import ReadinessCheck
from lexis.core.settings import Settings
from lexis.db.engine import create_engine
from lexis.db.migrate import head_revision
from lexis.db.session import make_sessionmaker
from lexis.quota.store import QuotaStore
from lexis.ratelimit.limiter import RateLimiter, connect_redis


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Startup runs before the first request, shutdown after the last one.

    Later milestones open and close resources here (Postgres, Redis, ONNX models).
    """
    app.state.started_at = time.monotonic()
    yield
    await app.state.engine.dispose()  # close pooled connections (ADR 0018)
    await app.state.redis.aclose()


def create_app(
    settings: Settings | None = None,
    readiness_checks: Sequence[ReadinessCheck] | None = None,
) -> FastAPI:
    """Build a new, independent Lexis app.

    Args:
        settings: configuration for this app. Defaults to reading the environment
            (`Settings()`: env vars > .env > defaults). Tests pass their own.
        readiness_checks: checks run by GET /ready. Defaults to Postgres, schema at the
            migration head, and Redis, from `settings`. Tests pass fakes.
    """
    settings = settings if settings is not None else Settings()
    configure_logging(settings)  # process-wide (ADR 0014)
    app = FastAPI(
        title="Lexis",
        summary="Bilingual (EN/ES) NLP inference platform",
        description=DESCRIPTION,
        version=__version__,
        openapi_tags=TAGS,
        license_info=LICENSE,
        openapi_external_docs=EXTERNAL_DOCS,
        generate_unique_id_function=operation_id,
        lifespan=lifespan,
        responses=APP_ERROR_RESPONSES,
    )
    app.state.settings = settings
    # Opens no connection yet: the pool connects on first use (ADR 0018).
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    redis = connect_redis(settings.redis_dsn(), timeout_s=settings.redis_timeout_s)
    app.state.redis = redis
    app.state.rate_limiter = RateLimiter(redis)
    app.state.quota_store = QuotaStore(redis)
    app.state.readiness_checks = list(
        readiness_checks
        if readiness_checks is not None
        else [
            PostgresCheck(engine),
            # Migrations never run on startup (instances would race); /ready reports a stale schema.
            SchemaCheck(engine, expected=head_revision()),
            RedisCheck(settings.redis_dsn()),
        ]
    )
    app.openapi = lambda: document_limits(problem_aware_openapi(app), settings)
    register_error_handlers(app)
    # Last added = outermost: RequestID → AccessLog → BodySizeLimit → app. The body limit is
    # innermost so its 413 has a request ID and is access-logged (ADR 0015).
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.include_router(probes.router)
    app.include_router(v1.router)
    app.include_router(admin_keys.router)
    return app
