"""Liveness and readiness probes, mounted at the root (not under /v1): ADR 0010.

- GET /health: is the process alive? Never touches dependencies.
- GET /ready:  can it serve traffic? Runs every registered readiness check.
"""

import time
from typing import Literal

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel

from lexis import __version__
from lexis.api.dependencies import SettingsDep
from lexis.core.readiness import ReadinessCheck, run_checks

router = APIRouter(tags=["probes"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    uptime_s: float


class CheckStatus(BaseModel):
    status: Literal["ok", "error"]
    latency_ms: float
    error: str | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, CheckStatus]


@router.get("/health", summary="Liveness probe")
async def health(request: Request) -> HealthResponse:
    started_at: float = request.app.state.started_at
    return HealthResponse(
        status="ok", version=__version__, uptime_s=round(time.monotonic() - started_at, 3)
    )


@router.get(
    "/ready",
    summary="Readiness probe",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
)
async def ready(request: Request, response: Response, settings: SettingsDep) -> ReadinessResponse:
    checks: list[ReadinessCheck] = request.app.state.readiness_checks
    results = await run_checks(checks, timeout_s=settings.ready_timeout_s)

    all_ok = all(result.status == "ok" for result in results.values())
    if not all_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadinessResponse(
        status="ready" if all_ok else "not_ready",
        checks={
            name: CheckStatus(status=r.status, latency_ms=r.latency_ms, error=r.error)
            for name, r in results.items()
        },
    )
