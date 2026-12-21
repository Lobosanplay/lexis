"""`GET /v1/me`: who is calling, and how much of its monthly quota is left (#40, #43)."""

from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from lexis.auth.dependencies import PrincipalDep
from lexis.quota.service import QuotaDep

router = APIRouter(tags=["account"])

_ME_EXAMPLE = {
    "id": "3hQ8kZp1VbT9wXcR",
    "name": "playground",
    "created_at": "2026-12-21T10:15:00Z",
    "last_used_at": "2026-12-21T16:42:09Z",
    "quota": {
        "limit": 10000,
        "used": 1234,
        "remaining": 8766,
        "resets_at": "2027-01-01T00:00:00Z",
    },
}


class Quota(BaseModel):
    limit: int = Field(description="Texts this key may process per UTC calendar month")
    used: int = Field(description="Texts successfully processed this month")
    remaining: int = Field(description="`limit - used`, never below 0")
    resets_at: datetime = Field(description="Start of the next UTC month, when `used` resets")


class MeResponse(BaseModel):
    id: str = Field(description="The key's public id (the part after `lx_`)")
    name: str = Field(description="Label given when the key was created")
    created_at: datetime
    last_used_at: datetime | None = Field(
        description="Last authenticated use, updated at most every "
        "LEXIS_API_KEY_LAST_USED_INTERVAL_S seconds"
    )
    quota: Quota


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
async def me(principal: PrincipalDep, quota: QuotaDep) -> MeResponse:
    """Which API key is this, and how much of its monthly quota is left?

    Useful to check a key works before calling the models; calling it charges nothing. Never
    returns the secret, which isn't stored anywhere.
    """
    status = await quota.status()
    return MeResponse(
        id=principal.public_id,
        name=principal.name,
        created_at=principal.created_at,
        last_used_at=principal.last_used_at,
        quota=Quota(
            limit=status.limit,
            used=status.used,
            remaining=status.remaining,
            resets_at=status.resets_at,
        ),
    )
