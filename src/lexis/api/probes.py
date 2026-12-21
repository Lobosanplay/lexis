"""Liveness and readiness probes, mounted at the root (not under /v1): ADR 0010.

- GET /health: is the process alive? Never touches dependencies.
- GET /ready:  can it serve traffic? Runs every registered readiness check.
"""

import time
from typing import Any, Literal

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


def _json_example(summary: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": {
            "application/json": {"examples": {"default": {"summary": summary, "value": value}}}
        }
    }


_READY_EXAMPLE = {
    "status": "ready",
    "checks": {
        "postgres": {"status": "ok", "latency_ms": 3.1},
        "schema": {"status": "ok", "latency_ms": 3.3},
        "redis": {"status": "ok", "latency_ms": 0.9},
    },
}
_NOT_READY_EXAMPLE = {
    "status": "not_ready",
    "checks": {
        "postgres": {"status": "ok", "latency_ms": 2.8},
        # A deploy that forgot to migrate (ADR 0019).
        "schema": {"status": "error", "latency_ms": 2.9, "error": "SchemaNotAtHeadError"},
        "redis": {"status": "ok", "latency_ms": 0.4},
    },
}


@router.get(
    "/health",
    summary="Liveness probe",
    responses={
        status.HTTP_200_OK: {
            "description": "The process is alive",
            **_json_example("Alive", {"status": "ok", "version": "0.1.0", "uptime_s": 3621.5}),
        }
    },
)
async def health(request: Request) -> HealthResponse:
    """Is the process alive? Always 200 while it can answer.

    Never touches the database or Redis, so a dependency outage can't make an orchestrator
    restart healthy containers. Use `/ready` to decide whether to send traffic.
    """
    started_at: float = request.app.state.started_at
    return HealthResponse(
        status="ok", version=__version__, uptime_s=round(time.monotonic() - started_at, 3)
    )


@router.get(
    "/ready",
    summary="Readiness probe",
    responses={
        status.HTTP_200_OK: {
            "description": "Every dependency check passed",
            **_json_example("All dependencies up", _READY_EXAMPLE),
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            # A probe answer, not an API error: same body as 200 (ADR 0013).
            "description": "At least one dependency check failed or timed out",
            **_json_example("Redis unreachable", _NOT_READY_EXAMPLE),
        },
    },
)
async def ready(request: Request, response: Response, settings: SettingsDep) -> ReadinessResponse:
    """Can this instance serve traffic? Runs every dependency check concurrently.

    Each check has its own timeout (`LEXIS_READY_TIMEOUT_S`). Errors show only the exception
    type, never messages (they contain hosts and ports).
    """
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
