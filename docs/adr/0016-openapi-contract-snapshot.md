# 0016: OpenAPI as a committed contract: snapshot, schema rules, operation IDs

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #26

## Context

The OpenAPI schema is generated from code, so any code change can alter it unnoticed. The M10 web client
will be generated from it. Before #26 the schema had no description, license, tag descriptions or
examples, and operation IDs like `health_health_get`.

## Decision

- **Snapshot**: `docs/api/openapi.json` is committed. `tests/contract/test_openapi_snapshot.py` fails on any
  difference and prints the regenerate command plus a diff. `scripts/export_openapi.py` writes it
  (`--check` to verify) and fails on any warning during generation.
- **Deterministic build** (`lexis.api.contract`): code defaults only, via a `Settings` subclass whose
  only source is init arguments, because limits from settings appear in the schema (ADR 0015). Rendered
  with 2-space indent, FastAPI key order, UTF-8 and a trailing newline.
- **Metadata** (`lexis.api.metadata`): description (errors, request IDs, limits, versioning), MIT license,
  external docs link, declared tags with descriptions. `problem_aware_openapi` now passes tags, license
  and external docs to `get_openapi`, which only includes what it's given.
- **Operation IDs** = endpoint function names (`generate_unique_id_function`), so names must be unique.
- **Schema rules** (`tests/contract/test_openapi_rules.py`) on the generated schema: tags, summary,
  docstring description, named responses, unique IDs, declared tags, Problem Details for errors (except
  `/ready` 503), and examples with summaries on every response, validated against the schema with
  `jsonschema` (dev dependency).
- **Deferred**: Schemathesis property-based tests to M4 (no input-accepting endpoint yet); oasdiff
  breaking-change classification to M10 (no consumer yet). Both are on the roadmap.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| No snapshot; rely on review of code | Schema effects of code changes aren't visible in a code diff |
| Snapshot built with the developer's settings | Non-deterministic: `.env` limits would change it |
| `pytest --snapshot-update` plugin (syrupy) | Another dependency; a 40-line script and test are clearer here |
| Operation IDs `tag-name` | Never collide, but wordier, and renaming a tag changes every ID |
| FastAPI default IDs | Ugly SDK method names; change when paths change |
| Validate examples with the Pydantic models | Needs walking routes; FastAPI 0.168 keeps included routers lazily (private `_IncludedRouter`). Validating against the schema checks what clients actually see |
| Schemathesis / oasdiff now | Nothing for them to find yet; added when they pay off |

## Consequences

- Every API change includes a regenerated snapshot; PRs say whether it's additive or breaking
  (runbook `change-the-public-api.md`).
- Dependency upgrades that alter schema generation show up as snapshot diffs (intended).
- New endpoints must have unique function names, tags declared in `TAGS`, docstrings and examples.
- `types-jsonschema` is pinned exactly until its newest release passes the 7-day cooldown.
