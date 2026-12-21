"""Operator endpoints to create, list and revoke API keys (issue #41, ADR 0022).

Every route requires `LEXIS_ADMIN_TOKEN` (router dependency). Not versioned: an operator tool,
not the public contract. Full paths, no router prefix (bug 0005).

Each action is logged on `lexis.admin` with the key's public id, never its secret.
"""

from datetime import datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Path, Query, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from lexis.api.dependencies import SettingsDep
from lexis.api.errors import (
    ADMIN_AUTH_ERROR_RESPONSES,
    INPUT_ERROR_RESPONSES,
    KEY_NOT_FOUND_RESPONSES,
    key_not_found,
)
from lexis.auth.admin import require_admin
from lexis.auth.keys import ALPHABET, PUBLIC_ID_LENGTH, generate_key, hash_secret
from lexis.auth.models import ApiKey
from lexis.auth.repository import ApiKeyRepository
from lexis.db.session import SessionDep

log = structlog.get_logger("lexis.admin")

router = APIRouter(
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses={**ADMIN_AUTH_ERROR_RESPONSES, **INPUT_ERROR_RESPONSES},
)

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
_PUBLIC_ID_PATTERN = rf"^[{ALPHABET}]{{{PUBLIC_ID_LENGTH}}}$"
KeyId = Annotated[
    str,
    Path(
        pattern=_PUBLIC_ID_PATTERN, description="The key's public id", examples=["3hQ8kZp1VbT9wXcR"]
    ),
]

_KEY_EXAMPLE: dict[str, Any] = {
    "id": "3hQ8kZp1VbT9wXcR",
    "name": "playground",
    "created_at": "2026-12-21T10:15:00Z",
    "last_used_at": "2026-12-21T16:42:09Z",
    "revoked_at": None,
    "rate_limit": None,
    "monthly_quota": None,
}


class CreateKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = (
        Field(description="A label for the key, e.g. who or what uses it", examples=["playground"])
    )
    rate_limit: int | None = Field(
        default=None,
        ge=1,
        le=100_000,
        description="Requests per rate-limit window for this key; omit for the server default",
        examples=[600],
    )
    monthly_quota: int | None = Field(
        default=None,
        ge=1,
        le=100_000_000,
        description="Texts per UTC month for this key; omit for the server default",
        examples=[250_000],
    )


class AdminKey(BaseModel):
    """A key as operators see it. Never the secret or its hash.

    Nullable fields default to None: FastAPI drops nulls from the OpenAPI document (examples
    included), so a *required* nullable field could never be shown as null in an example.
    Responses always include them.
    """

    id: str = Field(description="Public id (the part after `lx_`)")
    name: str
    created_at: datetime
    last_used_at: datetime | None = Field(
        default=None, description="Updated at most every 5 minutes"
    )
    revoked_at: datetime | None = None
    rate_limit: int | None = Field(
        default=None, description="Own requests-per-window limit; null = the server default"
    )
    monthly_quota: int | None = Field(
        default=None, description="Own texts-per-month quota; null = the server default"
    )

    @classmethod
    def of(cls, key: ApiKey) -> "AdminKey":
        return cls(
            id=key.public_id,
            name=key.name,
            created_at=key.created_at,
            last_used_at=key.last_used_at,
            revoked_at=key.revoked_at,
            rate_limit=key.rate_limit,
            monthly_quota=key.monthly_quota,
        )


class CreatedKey(AdminKey):
    key: str = Field(description="The full API key. Shown only in this response: store it now.")


class KeyPage(BaseModel):
    items: list[AdminKey]
    next_cursor: str | None = Field(
        default=None, description="Pass as `cursor` for the next page; null on the last page"
    )


def _unknown_cursor() -> RequestValidationError:
    # Through the normal validation handler: same VALIDATION_ERROR shape, `errors` included.
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", "cursor"), "msg": "No key with this id"}]
    )


def _example(summary: str, value: Any) -> dict[str, Any]:
    return {
        "content": {
            "application/json": {"examples": {"default": {"summary": summary, "value": value}}}
        }
    }


@router.post(
    "/admin/keys",
    status_code=status.HTTP_201_CREATED,
    summary="Create an API key",
    responses={
        status.HTTP_201_CREATED: {
            "description": "The new key. `key` is never shown again.",
            **_example(
                "A new key",
                {**_KEY_EXAMPLE, "last_used_at": None, "key": "lx_3hQ8kZp1VbT9wXcR_<secret>"},
            ),
        }
    },
)
async def create_key(
    body: CreateKeyRequest, session: SessionDep, settings: SettingsDep, response: Response
) -> CreatedKey:
    """Issue a new API key. The response is the only place the full key ever appears.

    Only its HMAC is stored. The response carries `Cache-Control: no-store`.
    """
    new = generate_key()
    stored = await ApiKeyRepository(session).add(
        public_id=new.public_id,
        name=body.name,
        secret_hash=hash_secret(settings.api_key_pepper_secret(), new.public_id, new.secret),
        rate_limit=body.rate_limit,
        monthly_quota=body.monthly_quota,
    )
    await session.commit()
    log.info("api_key_created", api_key_id=stored.public_id, name=stored.name)
    response.headers["Cache-Control"] = "no-store"  # browsers and proxies must not keep it
    return CreatedKey(**AdminKey.of(stored).model_dump(), key=new.plaintext.get_secret_value())


@router.get(
    "/admin/keys",
    summary="List API keys",
    responses={
        status.HTTP_200_OK: {
            "description": "A page of keys, newest first",
            **_example("One page", {"items": [_KEY_EXAMPLE], "next_cursor": None}),
        }
    },
)
async def list_keys(
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[
        str | None,
        Query(pattern=_PUBLIC_ID_PATTERN, description="`next_cursor` from the previous page"),
    ] = None,
) -> KeyPage:
    """Keys newest first, including revoked ones. Never returns secrets or hashes."""
    repository = ApiKeyRepository(session)
    after = None
    if cursor is not None:
        after = await repository.by_public_id(cursor)
        if after is None:
            raise _unknown_cursor()
    # One extra row tells whether another page exists, without a COUNT query.
    rows = await repository.list_page(limit=limit + 1, after=after)
    page = rows[:limit]
    log.info("api_keys_listed", count=len(page))
    return KeyPage(
        items=[AdminKey.of(key) for key in page],
        next_cursor=page[-1].public_id if len(rows) > limit else None,
    )


@router.post(
    "/admin/keys/{key_id}/revoke",
    summary="Revoke an API key",
    responses={
        status.HTTP_200_OK: {
            "description": "The key, now revoked (or already revoked: idempotent)",
            **_example("Revoked", {**_KEY_EXAMPLE, "revoked_at": "2026-12-21T17:00:00Z"}),
        },
        **KEY_NOT_FOUND_RESPONSES,
    },
)
async def revoke_key(key_id: KeyId, session: SessionDep) -> AdminKey:
    """Revoke a key: it stops working on the next request. Revoking again changes nothing.

    Keys are never deleted, so their usage history stays intact.
    """
    revoked = await ApiKeyRepository(session).revoke(key_id)
    if revoked is None:
        raise key_not_found()
    await session.commit()
    log.info("api_key_revoked", api_key_id=revoked.public_id, name=revoked.name)
    return AdminKey.of(revoked)
