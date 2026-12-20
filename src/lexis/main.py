"""Application factory (ADR 0009).

Run locally (from the repo root, so `.env` is found):

    uv run uvicorn --factory lexis.main:create_app --reload

`--factory` tells Uvicorn to call `create_app()` itself. Importing this module builds
nothing and reads no settings.
"""

import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from lexis import __version__
from lexis.core.settings import Settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Startup runs before the first request, shutdown after the last one.

    Later milestones open and close resources here (Postgres, Redis, ONNX models).
    """
    app.state.started_at = time.monotonic()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build a new, independent Lexis app.

    Args:
        settings: configuration for this app. Defaults to reading the environment
            (`Settings()`: env vars > .env > defaults). Tests pass their own.
    """
    app = FastAPI(
        title="Lexis",
        summary="Bilingual (EN/ES) NLP inference platform",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = settings if settings is not None else Settings()
    return app
