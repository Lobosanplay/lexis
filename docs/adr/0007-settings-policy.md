# 0007: Settings policy (twelve-factor config with pydantic-settings)

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #7

## Context

From M1 the app needs database and Redis URLs, an admin token, model paths and more. They differ
between a laptop, CI and Fly.io, and some are secrets. Without one rule, config ends up spread across
`os.environ[...]` calls, hard-coded defaults and leaked logs.

## Decision

- **One entry point**: `lexis.core.settings.Settings` (pydantic-settings 2.16, the project's first
  runtime dependency). No other module reads `os.environ`.
- **Naming**: `LEXIS_` prefix plus the field name in uppercase, **flat** (`LEXIS_POSTGRES_HOST`), sharing
  names with `compose.yaml`.
- **Source order**: real environment variables > `.env` in the working directory > field defaults.
  Production (Fly) has no `.env`; values come from `fly secrets` / env.
- **Secrets** are `SecretStr`: `repr`, `str` and `model_dump()` show `**********`. Reading one requires
  an explicit `.get_secret_value()`.
- **Fail fast**: validation runs at construction. Missing credentials produce one message naming the
  variables (`set LEXIS_POSTGRES_PASSWORD or LEXIS_DATABASE_URL`); invalid types and ranges are rejected.
- **Connections**: parts (local, shared with compose) or a full URL that overrides them (Fly).
  `database_dsn()` / `redis_dsn()` build URLs with **URL-encoded** credentials. The Postgres driver
  suffix (`+asyncpg`) is chosen in M2.
- **Production guard**: with `LEXIS_ENV=production`, any secret containing `change-me` (the
  `.env.example` placeholder) is rejected.
- **Immutable** (`frozen=True`); unknown keys in `.env` ignored (`extra="ignore"`).
- **`.env.example` is the catalogue**: every field listed with `[secret]`/`[config]`, default and a
  comment. A contract test fails on drift in either direction.
- **`.env` files can't be committed**: `.gitignore` plus a `forbid-env-files` pre-commit hook
  (catches `git add -f`), with gitleaks and the CI history scan behind it.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Policy only, code in M1 | A policy with no code can't be tested; M1 now only wires it in |
| Nested names (`LEXIS_POSTGRES__HOST`) | Double underscores are easy to get wrong; flat names match compose |
| URL only | Duplicates the password compose already reads from the parts |
| `os.environ` / python-dotenv directly | No types, no validation, secrets printable |
| dynaconf / YAML config files | Config in files diverges per environment; twelve-factor prefers env |
| Secret files (`/run/secrets`) | Not needed on Fly; pydantic-settings supports them if that changes |

## Consequences

- Every new setting = a field + a `.env.example` entry + a test (AGENTS.md §6). The drift test enforces the first two.
- Code that needs a secret calls `.get_secret_value()` at the last moment, and that line is easy to review.
- `Settings()` reads `.env` relative to the **current directory**: run the app from the repo root
  (documented in the runbook). Tests use an isolated temp dir and clear `LEXIS_*` variables.
- M1 adds a cached `get_settings()` for FastAPI dependency injection.
