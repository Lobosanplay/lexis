"""Input limits from settings (ADR 0015).

- `TextBatchDep`: a parsed `TextBatch` that also respects this app's `max_texts_per_request` and
  `max_text_chars`. Violations are raised as ordinary validation errors, so clients get the
  same 422 Problem Details (with exact `loc`) as for any other invalid field.
- `document_limits`: writes the configured values into the OpenAPI schema (`maxItems`,
  `maxLength`), so docs and generated clients show the real limits.

Usage in an endpoint (the batch must be the endpoint's only body parameter, so the body is
`{"texts": [...]}` rather than `{"batch": {"texts": [...]}}`):

    @router.post("/classify/{task}")
    async def classify(task: str, batch: TextBatchDep) -> ...:
"""

from typing import Annotated, Any

from fastapi import Depends
from fastapi.exceptions import RequestValidationError

from lexis.api.dependencies import SettingsDep
from lexis.api.schemas import TextBatch
from lexis.core.settings import Settings

# Names FastAPI may give the schema in components (the -Input variant appears if the same
# model is also used as a response model with different serialization).
_TEXT_BATCH_SCHEMAS = ("TextBatch", "TextBatch-Input")


def check_text_batch(batch: TextBatch, settings: SettingsDep) -> TextBatch:
    # Error dicts mirror Pydantic's (`type`, `loc`, `msg`) so the 422 looks the same as any
    # other validation error. `type` values are Pydantic's own for the same rules.
    if len(batch.texts) > settings.max_texts_per_request:
        # Reported alone: no point checking each text of a batch that is rejected anyway.
        raise RequestValidationError(
            [
                {
                    "type": "too_long",
                    "loc": ("body", "texts"),
                    "msg": f"List should have at most {settings.max_texts_per_request} items",
                }
            ]
        )
    errors = [
        {
            "type": "string_too_long",
            "loc": ("body", "texts", index),
            "msg": f"String should have at most {settings.max_text_chars} characters",
        }
        for index, text in enumerate(batch.texts)
        if len(text) > settings.max_text_chars  # characters (code points), not bytes
    ]
    if errors:
        raise RequestValidationError(errors)
    return batch


TextBatchDep = Annotated[TextBatch, Depends(check_text_batch)]


def document_limits(schema: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Add this app's limits to the TextBatch schema. Idempotent; returns `schema`."""
    components = schema.get("components", {}).get("schemas", {})
    for name in _TEXT_BATCH_SCHEMAS:
        if name in components:
            texts = components[name]["properties"]["texts"]
            texts["maxItems"] = settings.max_texts_per_request
            texts["items"]["maxLength"] = settings.max_text_chars
    return schema
