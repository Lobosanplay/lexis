# 0004: A settings validation error printed secret values (passwords, the pepper) in plain text

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-21 · **Date fixed:** 2026-12-21
- **Severity:** high (credentials in startup crash logs, which are shipped to log storage)
- **Area:** core (settings)
- **Issue/PR:** #39
- **Resolution:** fixed
- **Fix commit:** see PR for #39

## Symptom

Starting the image without `LEXIS_API_KEY_PEPPER` failed as intended, but the error quoted the input:

```text
  Value error, set LEXIS_API_KEY_PEPPER (at least 32 characters) [type=value_error,
  input_value={'env': 'development', 'l..., 'redis_password': 'x'}, input_type=dict]
```

With real values, a probe showed `REAL-REDIS-PASSWORD` in the message for a missing pepper, and the pepper
itself in the message for a pepper that was too short (`input_value='REAL-SHORT-PEPPER'`).

## How to reproduce

From the repo root (the subshell runs in `/tmp`, so no `.env` supplies the pepper):

```bash
(cd /tmp && LEXIS_POSTGRES_PASSWORD=x LEXIS_REDIS_PASSWORD=REAL-REDIS-PASSWORD \
  uv run --project "$OLDPWD" python -I -c "from lexis.core.settings import Settings; Settings()") \
  2>&1 | grep -c REAL-REDIS-PASSWORD
```

Before the fix this prints `1`; after it, `0`.

## Root cause

Pydantic adds `input_value` to every validation error. For a field error it's that field's raw input; for
a `model_validator(mode="after")` error it's the whole input dict, truncated but often including
passwords. The raw input is a plain `str` from the environment: `SecretStr` masks the value only after
validation has wrapped it, so the error sees the unmasked text. This existed since the settings policy
(ADR 0007); #39 made it likely in practice, because a deploy that forgets the new required pepper hits
exactly this path, and the crash is logged.

## Fix

`hide_input_in_errors=True` in `Settings.model_config` (`src/lexis/core/settings.py`). Errors still name the
variable and the rule (`set LEXIS_API_KEY_PEPPER`, `too_short`), which is all an operator needs.

## Regression test

`tests/unit/test_settings.py::test_validation_errors_never_contain_secret_values`: three broken
configurations (model-level error, field error on a secret, field error on a non-secret) with known secret
values set; none may appear in the message. Two of the three failed before the fix.

## Prevention

- Any model that validates secrets sets `hide_input_in_errors=True`.
- Test error paths with real-looking secret values, not only happy paths: `SecretStr` protects the
  *validated* object, not the raw input.

## Lessons / concepts

- [Twelve-factor config](../concepts/twelve-factor-config.md): fail fast, but the failure message is itself
  output that ends up in logs.
- Found by reading real output (the image smoke step), not by a test written in advance.
