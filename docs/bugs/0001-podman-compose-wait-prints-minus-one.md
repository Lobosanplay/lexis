# 0001: `podman compose up --wait` prints `-1` per container; missing variables show a traceback

- **Date found:** 2026-12-20 · **Date fixed:** n/a (upstream behaviour, documented)
- **Severity:** low (cosmetic, no functional impact)
- **Area:** infra
- **Issue/PR:** #6
- **Resolution:** upstream – documented
- **Fix commit:** n/a

## Symptom

1. Every successful `podman compose up -d --wait` ends with one `-1` per container:

   ```text
   lexis_postgres_1
   lexis_redis_1
   -1
   -1
   ```

   It looks like an error code, but the command exits `0` and both containers are `(healthy)`.

2. With a required variable missing, compose correctly refuses to start, but prints a Python
   traceback before our message:

   ```text
       raise ValueError(
   ValueError: required variable LEXIS_POSTGRES_PASSWORD is missing a value: set LEXIS_POSTGRES_PASSWORD in .env (see .env.example)
   Error: executing /usr/bin/podman-compose --env-file … config: exit status 1
   ```

## How to reproduce

Fedora 44, Podman 5.8.11, podman-compose 1.6.0 (dnf), rootless.

```bash
podman compose up -d --wait; echo "exit=$?"         # 1: prints -1 -1, exit=0
env -u LEXIS_POSTGRES_PASSWORD podman compose --env-file <file-without-it> config   # 2
```

## Root cause

1. `podman compose` delegates to the external provider `/usr/bin/podman-compose`. With
   `--verbose`, its implementation of `--wait` is visible:

   ```text
   INFO:podman_compose:podman wait --condition=healthy --ignore lexis_postgres_1 lexis_redis_1
   -1
   -1
   ```

   `podman wait` was designed to wait for containers to **exit** and print their exit codes. With
   `--condition=healthy` the containers never exit, so there's no exit code yet and Podman prints
   `-1`. podman-compose's own source comments on it ("podman wait will return always with a rc -1")
   and passes the output through.

2. podman-compose raises a Python `ValueError` for `${VAR:?message}` and doesn't catch it, so the
   interpreter prints the stack trace. Docker Compose prints only the message. Behaviour (refuse to
   start, exit code 1) is the same.

## Fix

No code change: both are upstream podman-compose behaviours and the outcomes are correct. Mitigations:

- Documented in the runbook so nobody reads `-1` as a failure. Check `$?` and `podman ps` instead.
- CI runs the same file with Docker Compose (`compose` job), which shows the clean behaviour and
  proves the file isn't Podman-specific.

## Regression test

None possible in our test suite (it's tool output). The CI `compose` job checks that the services
boot healthy and respond.

## Prevention

- Judge success by **exit code and health status**, never by unexpected output alone.
- Use `--verbose` to see which underlying command a wrapper tool runs.

## Lessons / concepts

- [Containers and compose](../concepts/containers-and-compose.md): `podman compose` is a front-end that calls a provider.
