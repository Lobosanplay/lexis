# 0017: Production container image: Debian slim base, uv multi-stage, non-root

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #27

## Context

The API must ship as one image, built the same way with Podman (local, ADR 0001) and Docker (CI, Fly.io in
M11). M4 adds ONNX Runtime, whose wheels exist for glibc (manylinux) but not musl. The image must be
small, run as non-root, contain no secrets or build tools, and be checked in CI.

## Decision

- **Base**: `python:3.13.18-slim-trixie` (Debian 13), pinned by tag **and digest**, in both the builder and
  runtime stages (the venv's interpreter path must exist in the runtime).
- **Build**: multi-stage. The builder copies the static `uv` binary (0.13.15, digest-pinned), then
  `uv sync --locked --no-dev --no-install-project` after copying only `pyproject.toml` + `uv.lock` (cached
  layer), then the project as a non-editable package into `/opt/venv`. Bytecode compiled at build time.
  No bind mounts (bug 0003).
- **Runtime**: only `/opt/venv` is copied (root-owned, not writable by the app). The base image's pip and
  the ensurepip wheel are removed. User `lexis`, UID/GID 10001, `USER 10001:10001` (numeric).
  `WORKDIR /app` is empty, so no `.env` is ever read. Defaults `LEXIS_ENV=production`, JSON logs.
- **Process**: `uvicorn --factory lexis.main:create_app --host 0.0.0.0 --port 8000` in exec form (PID 1 gets
  SIGTERM). One process per container; scale with replicas.
- **Healthcheck**: `python -m lexis.healthcheck` (stdlib only, liveness `/health`). In the Containerfile
  (kept only with `--format docker` under Podman) and in compose (works with both).
- **Build context**: a single `.dockerignore` (Podman reads it too; a `.containerignore` would take
  precedence and is forbidden by a test). Excludes `.env*`, `.git`, `.venv`, tests, docs, scripts.
- **Compose**: `api` service behind the `app` profile; `read_only`, `tmpfs /tmp`, `cap_drop: [ALL]`,
  `no-new-privileges`, loopback port, waits for healthy Postgres/Redis, overrides hosts to service names
  and `LEXIS_ENV=development`.
- **CI**: required job `image (build, smoke, scan)`: Docker build, `scripts/smoke-image.sh` (health/ready,
  Problem Details, non-root, no pytest/pip/gcc/uv, no env files anywhere, code not writable), image size in
  the job summary, Trivy 0.77.0 (checksum-verified binary) report, gate on fixable HIGH/CRITICAL.
- **Updates**: Dependabot `docker` ecosystem (7-day cooldown, Python minor bumps ignored).

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Alpine | musl: no ONNX Runtime wheels (M4); slower installs from source |
| Distroless Python | Python version tied to Debian's; no shell for the healthcheck or debugging |
| Chainguard/Wolfi | Smaller CVE count, but free tags are `latest`-only, which defeats version pinning |
| Tag-only pins | A tag can be re-pointed to different content; digests are immutable |
| `.containerignore` + `.dockerignore` | Two files to keep in sync; Podman reads `.dockerignore` anyway |
| Bind-mounting `uv.lock`/`pyproject.toml` | Breaks rootless Podman on SELinux (bug 0003) |
| `api` started by default in compose | Rebuilds on every `up` and competes with `uvicorn --reload` for port 8000 |
| Extend the `compose` CI job | Slower, mixes concerns; a separate job runs in parallel and names the failure |
| `aquasecurity/trivy-action` | A third-party Action runs with CI's permissions; a pinned, checksum-verified binary is the same pattern as gitleaks (ADR 0005) |
| Gate on all HIGH/CRITICAL | 51 Debian findings without a fix today: always red, so the signal would be ignored |

## Consequences

- Image size: 192 MB unpacked per Podman locally; 62 MB as reported by Docker's `image inspect` in CI
  (consistent with a compressed size; the two tools measure differently, so compare like with like). Removing pip in a later layer hides it from the final filesystem
  (and the scanner) but doesn't shrink the base layer.
- Unfixed Debian findings (51 HIGH at the time) are visible in the CI report but don't block; they clear as
  Debian ships fixes and Dependabot bumps the digest.
- A 7th required check: renaming the job means editing `.github/rulesets/main.json` and re-applying.
- Podman users build with `--format docker` to keep the image's HEALTHCHECK; compose doesn't need it.
- Dependabot does detect a file named `Containerfile` (verified by PR #35, 2026-12-21).
- Dependabot's cooldown can't apply to ghcr.io images (no publication date from the registry; warning on
  PR #35). uv minor bumps are therefore ignored and upgraded deliberately; patch bumps are reviewed by
  hand against the 7-day rule (issue #36, runbook).
