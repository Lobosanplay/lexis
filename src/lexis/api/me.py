"""`GET /v1/me`: who is calling (issue #40, ADR 0021). Quota and usage fields arrive with #43."""

from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from lexis.auth.dependencies import PrincipalDep

router = APIRouter(tags=["account"])

_ME_EXAMPLE = {
    "id": "3hQ8kZp1VbT9wXcR",
    "name": "playground",
    "created_at": "2026-12-21T10:15:00Z",
    "last_used_at": "2026-12-21T16:42:09Z",
}


class MeResponse(BaseModel):
    id: str = Field(description="The key's public id (the part after `lx_`)")
    name: str = Field(description="Label given when the key was created")
    created_at: datetime
    last_used_at: datetime | None = Field(
        description="Last authenticated use, updated at most every "
        "LEXIS_API_KEY_LAST_USED_INTERVAL_S seconds"
    )


@router.get(
    "/v1/me",
    summary="Describe the calling API key",
    responses={
        status.HTTP_200_OK: {
            "description": "The key that authenticated this request",
            "content": {
                "application/json": {
                    "examples": {"default": {"summary": "A key", "value": _ME_EXAMPLE}}
                }
            },
        }
    },
)
async def me(principal: PrincipalDep) -> MeResponse:
    """Which API key is this? Useful to check a key works before calling the models.

    Never returns the secret, which isn't stored anywhere.
    """
    return MeResponse(
        id=principal.public_id,
        name=principal.name,
        created_at=principal.created_at,
        last_used_at=principal.last_used_at,
    )
