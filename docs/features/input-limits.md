# Feature: input limits

- **Milestone / Issue / PR:** M1 / #25 / see devlog 2026-12-20
- **Status:** shipped (used by the M4 inference endpoints)

## What it does

Puts a ceiling on every input before any inference work happens: request body size, number of
texts per request, and characters per text. Each limit is checked as early and as cheaply as
possible:

```text
request → body size (413, before parsing) → JSON → shape: types, blank, unknown fields (422)
        → settings limits: texts per request, characters per text (422) → endpoint
```

## How it works

- `src/lexis/api/body_limit.py`: `BodySizeLimitMiddleware` (pure ASGI, innermost):
  - a declared `Content-Length` over the limit → 413 at once; no byte is read;
  - otherwise bytes are counted as they are read (chunked uploads have no `Content-Length`),
    and reading stops with a 413 once the limit is passed.
- `src/lexis/api/schemas.py`: `TextBatch` (`{"texts": [...]}`): at least one text, each trimmed and
  non-blank, unknown fields rejected.
- `src/lexis/api/limits.py`: `TextBatchDep` checks the parsed batch against this app's settings and
  raises a normal validation error with the exact location; `document_limits` writes the configured
  values into OpenAPI (`maxItems`, `maxLength`).

M4 endpoints use it like this (the batch must be the only body parameter):

```python
@router.post("/classify/{task}")
async def classify(task: str, batch: TextBatchDep) -> ...:
```

## Contract

```json
{"texts": ["I love this product", "  No me gustó nada  "]}
```

Accepted texts reach the endpoint trimmed (`"No me gustó nada"`). Real responses (default limits):

```text
2 valid texts                       → 200
a 10,001-character text at index 1  → 422 errors: [{"loc": ["body","texts",1], "type": "string_too_long",
                                        "msg": "String should have at most 10000 characters"}]
33 texts                            → 422 errors: [{"loc": ["body","texts"], "type": "too_long",
                                        "msg": "List should have at most 32 items"}]
3 MB body (with or without Content-Length) → 413 code PAYLOAD_TOO_LARGE
```

| Rule | Status | `type` / `code` |
| --- | --- | --- |
| Body over `LEXIS_MAX_BODY_BYTES` | 413 | `PAYLOAD_TOO_LARGE` |
| Empty list | 422 | `too_short` at `["body","texts"]` |
| More than `LEXIS_MAX_TEXTS_PER_REQUEST` texts | 422 | `too_long` at `["body","texts"]` (reported alone) |
| Empty or whitespace-only text | 422 | `string_too_short` at `["body","texts",i]` |
| Text over `LEXIS_MAX_TEXT_CHARS` after trimming | 422 | `string_too_long` at `["body","texts",i]` |
| Unknown field (e.g. `txets`) | 422 | `extra_forbidden` |

## Rules and limits

- **Characters, not bytes**: `ñ` and `🙂` count as one each. Python counts Unicode code points, so an
  emoji built from several code points (e.g. a family emoji) counts as several.
- Length is measured **after** trimming surrounding whitespace.
- Limits are inclusive: exactly `LEXIS_MAX_TEXT_CHARS` characters is accepted.
- **Startup check**: `LEXIS_MAX_BODY_BYTES` must be at least
  `texts × chars × 6 + 65,536` bytes, otherwise the app refuses to start. 6 bytes because
  `json.dumps` escapes non-ASCII by default (`ñ` → `ñ`); 64 KiB for keys, quotes, commas and
  whitespace. With the defaults: 32 × 10,000 × 6 + 65,536 = 1,985,536 ≤ 2,097,152.
- A 413 from the `Content-Length` check is access-logged with route `<unmatched>` (routing hasn't run).

## Configuration

| Variable | Default | Range |
| --- | --- | --- |
| `LEXIS_MAX_TEXT_CHARS` | `10000` | 1 to 1,000,000 |
| `LEXIS_MAX_TEXTS_PER_REQUEST` | `32` | 1 to 1,024 |
| `LEXIS_MAX_BODY_BYTES` | `2097152` (2 MiB) | 1,024 to 64 MiB, and ≥ the startup minimum |

## How to test it

```bash
uv run pytest tests/unit/test_input_limits.py
# Against a running server, once an endpoint uses TextBatchDep (M4):
head -c 3000000 /dev/zero | tr '\0' ' ' > /tmp/big.json
curl -s -H 'content-type: application/json' --data-binary @/tmp/big.json localhost:8000/v1/...  # 413
```

## Known limitations / future work

- Per-key rate limits and quotas arrive in M2; these limits bound a single request only.
- Long texts are rejected, not truncated. Model-level token truncation (512 tokens) is M4's concern.
- Uvicorn has no body limit of its own; on Fly.io (M11) the proxy adds an outer ceiling.
