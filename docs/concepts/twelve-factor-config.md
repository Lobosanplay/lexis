# Concept: twelve-factor configuration, typed settings and secrets

- **First used in:** issue #7 · `src/lexis/core/settings.py`, `.env.example`, `tests/unit/test_settings.py`, `tests/contract/test_env_example.py`, ADR 0007

## In one sentence

Anything that changes between environments (hosts, passwords, log level) lives **outside the code**
in environment variables, is loaded once into a typed, validated object, and secrets inside it can't
be printed by accident.

## The problem it solves

- Hard-coded config means a code change (and a deploy) to change a password, plus secrets in git history.
- Scattered `os.environ["X"]` calls fail late (on the first request that needs X) with a `KeyError`.
- Config is all strings: `"5432"` vs `5432`, `"false"` that is truthy.
- `print(settings)` or an error log can dump every password.

## How it works

**The twelve-factor rule (factor III, "Config")**: store config in the environment. The same build
runs everywhere; only the environment differs. A good test: could you open-source the repo right now
without leaking credentials?

**Source order in Lexis** (first match wins):

```text
1. real environment variable   LEXIS_POSTGRES_PORT=6000 uv run …   (CI, Fly secrets, your shell)
2. .env file                   LEXIS_POSTGRES_PORT=5433            (local development only)
3. default in Settings         postgres_port: int = 5432
```

**pydantic-settings** maps each field to `LEXIS_<FIELD>`, converts types (`"5432"` → `5432`), validates
(`ge=1, le=65535`), and raises one `ValidationError` listing every problem at startup (**fail fast**).

**`SecretStr`** wraps a value so `repr`/`str`/`model_dump()` show `**********`. You must call
`.get_secret_value()` explicitly, which makes every place that touches a secret visible in review.

**URL encoding**: credentials go inside a URL, where `@ : /` have meaning. The password `p@ss:/word`
unencoded gives `postgresql://lexis:p@ss:/word@127.0.0.1…`: two `@`, and the driver reads `ss:` as
the host. Encoded: `p%40ss%3A%2Fword`.

## How Lexis uses it

```python
from lexis.core.settings import Settings

settings = Settings()  # reads env > .env > defaults, validates, or raises
settings.postgres_port  # 5432 (int)
settings.database_dsn()  # SecretStr('**********')
settings.database_dsn().get_secret_value()  # the real URL: only where a driver needs it
```

Behaviour proven by tests, each seen red by breaking the code on purpose:

| Break | Test that caught it |
| --- | --- |
| Password typed `str` instead of `SecretStr` | `test_secrets_never_appear_in_repr_or_str` (+5 others) |
| Password not URL-encoded | `test_database_url_is_built_from_parts_with_password_url_encoded` |
| Production guard disabled | `test_production_rejects_placeholder_secrets` ×3 |
| Guard rejecting everything | `test_production_accepts_real_secrets` (added because **coverage** showed the success path was untested) |
| `frozen=False` | `test_settings_are_immutable` |
| Variable removed from `.env.example` | `test_env_example_documents_exactly_the_settings_fields` |

The forced commit `git add -f .env` was blocked by the `forbid-env-files` hook.

## Pitfalls

- Reading `os.environ` directly somewhere else bypasses validation and the catalogue. Always go through `Settings`.
- Tests that inherit the developer's real `.env` or shell variables pass on one machine and fail on
  another. Lexis's tests run in a temp dir with `LEXIS_*` cleared.
- `.env` is found relative to the **current working directory**, not the repo.
- `.get_secret_value()` inside a log call defeats the purpose.
- Changing `.env` doesn't affect a running process. Settings are read once at startup (and frozen).
- `# type: ignore` to silence an `Optional` error hides a real question. Narrow the type with
  `assert x is not None` instead (done in `test_secrets_are_still_readable_on_purpose`).

## Interview check

- *What is twelve-factor config?* Config that varies per deploy lives in environment variables,
  strictly separate from code.
- *Why fail fast on config?* A missing variable should stop the deploy at startup with a clear
  message, not cause errors under traffic.
- *How do you keep secrets out of logs?* Wrap them in a type (`SecretStr`) whose string form is masked,
  and log identifiers rather than values.
- *Env vars vs a secrets manager?* Env vars are the interface; a manager (Fly secrets, Vault, AWS SM)
  is how they're stored and injected securely.

## Further reading

- The Twelve-Factor App, III. Config: https://12factor.net/config
- pydantic-settings: https://docs.pydantic.dev/latest/concepts/pydantic_settings/
- Pydantic secret types: https://docs.pydantic.dev/latest/api/types/#pydantic.types.SecretStr
