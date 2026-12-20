# Runbook: change the public API safely

## When to use this

You changed an endpoint, a request/response model, an error response, the API metadata or a setting
that appears in the schema (the input limits), and `test_schema_matches_the_committed_snapshot` fails.

## Before you start

- Read the failing test's diff: it shows the first lines that changed.
- Know who consumes the API: the M10 web client (generated from `docs/api/openapi.json`) and external users.

## Steps

1. **Make sure the change is intended.** If the diff shows something you didn't mean to change, fix
   the code instead of regenerating.
2. **Regenerate the snapshot:**

   ```bash
   uv run python scripts/export_openapi.py
   ```

   It uses code defaults only, so your `.env` doesn't matter. It fails (writing nothing) if schema
   generation warns, e.g. a duplicate operation ID.
3. **Review the diff** of `docs/api/openapi.json` (`git diff docs/api/openapi.json`) and classify it:
   - **Additive** (new endpoint, new optional field, new response field): fine in `/v1`.
   - **Breaking** (removed/renamed field or endpoint, newly required field, tighter validation, changed
     type or status code): don't ship in `/v1`. Add the new shape alongside, deprecate the old one, or
     plan `/v2` (ADR 0010). Record the decision in an ADR.
4. **Keep the docs honest:** examples (validated against the schema by
   `test_every_response_has_examples_that_match_its_schema`), the feature doc of the endpoint, and the
   error catalogue if you added a code.
5. **Run the contract tests:** `uv run pytest -m contract`.
6. **Commit the snapshot with the code** and say in the PR description whether the change is additive
   or breaking.

## Verify

```bash
uv run python scripts/export_openapi.py --check   # "openapi.json is up to date", exit 0
uv run pytest -m contract
```

## Roll back

Revert the code change; then `uv run python scripts/export_openapi.py` restores the previous snapshot
(or `git restore docs/api/openapi.json` if you haven't committed it).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Snapshot differs but you changed no API code | A dependency upgrade (FastAPI, Pydantic) changed schema generation | Review the diff; regenerate if it's cosmetic; mention it in the upgrade PR |
| Script exits 1 with `UserWarning: Duplicate Operation ID` | Two endpoint functions share a name | Rename one: operation IDs are function names (ADR 0016) |
| `test_every_operation_is_documented` fails | New endpoint without tags, summary or docstring | Add them; the docstring becomes the description |
| `test_every_tag_used_is_declared…` fails | New tag not in `lexis.api.metadata.TAGS` | Declare it with a description |
| `maxLength`/`maxItems` differ from your `.env` | Expected: the contract shows defaults | Nothing to fix |

## Related

- ADR 0016 · [API contracts concept](../concepts/api-contracts-and-schema-snapshots.md) · ADR 0010 (versioning)
