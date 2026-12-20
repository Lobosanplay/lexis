"""Public API, version 1 (ADR 0010). Endpoints arrive in M4 (`/v1/models`, `/v1/classify/...`)."""

from fastapi import APIRouter

from lexis.api.errors import VALIDATION_ERROR_RESPONSES

router = APIRouter(prefix="/v1", responses=VALIDATION_ERROR_RESPONSES)
