# 0015: Input limits: body size middleware, shared TextBatch schema, limits from settings

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #25

## Context

M4 adds inference, where a few client bytes become a lot of CPU and memory. Every input must be
bounded before then, configurable per environment (`LEXIS_*` settings, ADR 0007), reported in the
Problem Details format (ADR 0013), and visible in OpenAPI for the M10 client.

## Decision

- **Settings**: `LEXIS_MAX_TEXT_CHARS` (10,000), `LEXIS_MAX_TEXTS_PER_REQUEST` (32),
  `LEXIS_MAX_BODY_BYTES` (2 MiB), with hard ranges. A model validator rejects a body limit smaller than
  `texts × chars × 6 + 64 KiB` (worst-case JSON escaping), so contradictory settings fail at startup.
- **Body limit**: pure-ASGI `BodySizeLimitMiddleware`, innermost (inside RequestID and AccessLog). It
  rejects a declared `Content-Length` over the limit without reading, and counts streamed bytes
  otherwise. The streaming path raises `HTTPException(413)`, because FastAPI converts any other
  exception during body reading into a 400.
- **Schema**: `TextBatch` in `lexis.api.schemas`: non-empty list, each text trimmed and non-blank,
  `extra="forbid"`.
- **Settings limits** in a dependency (`TextBatchDep`), because schema classes are fixed at import time
  while settings belong to each app (ADR 0009). It raises `RequestValidationError` with Pydantic-style
  `type`/`loc`/`msg`, so the 422 is identical to any other validation error. A too-large batch is
  reported once, without per-text errors.
- **OpenAPI**: `document_limits` writes the configured `maxItems`/`maxLength` into the schema.
  `VALIDATION_ERROR_RESPONSES` becomes `INPUT_ERROR_RESPONSES` and also documents the 413.
- New error code `PAYLOAD_TOO_LARGE` (413).
- Over-limit texts are rejected (422), never truncated.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Limits as constants in the schema (`Field(max_length=...)`) | Accurate OpenAPI for free, but not configurable per environment as the issue requires |
| Building schema classes per app (`create_model`) | Dynamic types defeat static typing and make the M10 client unstable |
| Body limit derived from the other two (no setting) | Hidden value; an explicit setting plus a startup check is easier to reason about |
| Trusting `Content-Length` only | Chunked uploads omit it |
| Silently truncating long texts | Hides data loss; truncation to model tokens belongs in M4 |
| Body limit at the proxy only | Not present locally or in tests; Fly's proxy will add an outer ceiling anyway |

## Consequences

- Every input-accepting endpoint uses `TextBatchDep` (or its own dependency for other inputs) and a
  router with `INPUT_ERROR_RESPONSES`.
- The batch must be the endpoint's only body parameter, or FastAPI embeds it under its name.
- A 413 from the `Content-Length` check is logged with route `<unmatched>` (routing hasn't run).
- Raising the text limits may require raising `LEXIS_MAX_BODY_BYTES`; the startup check says by how much.
