"""Request schemas shared by several endpoints (ADR 0015).

These carry the *structural* rules (types, non-empty, trimmed). Limits that come from
settings (`max_text_chars`, `max_texts_per_request`) can't live here, because a class is
defined once at import time while settings belong to each app: they are checked by
`lexis.api.limits.TextBatchDep`.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Surrounding whitespace is removed first, then the length rules apply, so "   " is empty.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TextBatch(BaseModel):
    """One or more texts to process in a single request."""

    # A typo like "txets" must fail loudly instead of being silently ignored.
    model_config = ConfigDict(extra="forbid")

    texts: list[Text] = Field(
        min_length=1,
        description="Texts to process. Each is trimmed; blank texts are rejected. "
        "Limits (characters per text, texts per request) are shown as maxLength/maxItems.",
        examples=[["I love this product", "No me gustó nada"]],
    )
