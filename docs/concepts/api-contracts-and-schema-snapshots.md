# Concept: API contracts, OpenAPI and schema snapshot testing

- **First used in:** issue #26 · `src/lexis/api/contract.py`, `docs/api/openapi.json`, ADR 0016

## In one sentence

The OpenAPI schema is a promise to every client. Committing it and failing a test whenever it
changes turns each API change into a visible, reviewed diff instead of an accident.

## The problem it solves

FastAPI generates the schema from code, so *any* code change can silently change the contract: a
renamed field, a new required parameter, a different status code. The M10 web client is generated from
this schema; an unnoticed change breaks it at runtime, not at build time.

## How it works

**Snapshot (golden-file) testing.** Store the expected output in the repo and compare on every run:

```text
code ──generate──▶ schema ──compare──▶ docs/api/openapi.json (committed)
                                 │ differs?
                                 ▼
             test fails: "run uv run python scripts/export_openapi.py" + a diff
```

The test doesn't decide whether the change is good; it forces a human to *look*. The regenerated
file appears in the PR diff, where reviewers see exactly what changed for clients.

**A snapshot must be deterministic.** Same code → byte-identical file. Lexis builds it from code
defaults only (`_DefaultsOnlySettings` ignores env vars and `.env`), because since #25 configured limits
appear in the schema. A stable format (2-space indent, trailing newline) keeps diffs small.

**Breaking vs non-breaking changes** (for clients):

| Non-breaking (additive) | Breaking |
| --- | --- |
| New endpoint, new optional field, new response field | Removing/renaming a field or endpoint |
| New error code clients may ignore | Making an optional field required |
| Looser validation | Tighter validation, changed types, changed status codes |

Breaking changes need a new version (`/v2`, ADR 0010) or a deprecation period.

**Schema rules ("linting" the contract).** Tests over the generated schema enforce quality for every
future endpoint: tags, summary, description, named responses, examples, unique `operationId`, and Problem
Details for errors.

**`operationId`** names each operation; generators turn it into method names. FastAPI's default
(`health_health_get`) is long and changes if the path changes, so Lexis uses the function name.

**Examples are part of the contract**, so they're validated against the schema with `jsonschema`. An
example that no longer matches (a renamed field) fails the build instead of misleading users.

## How Lexis uses it

- `uv run python scripts/export_openapi.py` regenerates the snapshot; `--check` fails with a diff.
- The script treats warnings as errors: FastAPI's "Duplicate Operation ID" warning would otherwise still
  write a broken snapshot.
- Breaks caught in #26: a renamed field, a missing docstring, duplicate IDs, an example with the wrong
  type, settings read from env, tags/license lost by `get_openapi`, an undeclared tag, an example
  without a summary.

## Pitfalls

- **Snapshots are only as good as the review.** Regenerating without reading the diff defeats the point.
- **Environment-dependent output** makes snapshots flaky (here: limits from settings).
- `get_openapi(...)` only includes what you pass it: a custom `app.openapi` silently dropped tags and
  license until a test checked them.
- Writing example JSON by hand drifts; build examples from the real models, or validate them.
- FastAPI internals change: 0.168 no longer copies included routes into `app.routes`. Test the
  generated schema, not private route objects.

## Interview check

- *How do you stop accidental breaking API changes?* Commit the schema, fail CI on unreviewed changes,
  classify changes as breaking or not, version breaking ones.
- *What's a snapshot test's weakness?* It detects change, not correctness; it relies on review.
- *Why care about `operationId`?* It becomes the method name in generated SDKs.

## Further reading

- OpenAPI 3.1 specification: https://spec.openapis.org/oas/v3.1.0
- FastAPI, extending OpenAPI: https://fastapi.tiangolo.com/how-to/extending-openapi/
- oasdiff (breaking-change detection, planned for M10): https://github.com/oasdiff/oasdiff
- Schemathesis (property-based API testing, planned for M4): https://schemathesis.readthedocs.io/
