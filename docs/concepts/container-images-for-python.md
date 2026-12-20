# Concept: container images for Python (layers, caching, multi-stage, non-root, digests)

- **First used in:** issue #27 · `Containerfile`, `.dockerignore`, `scripts/smoke-image.sh`, ADR 0017

## In one sentence

An image is a stack of read-only layers built from a recipe; order the recipe so slow steps are cached,
ship only what runs, and run it as a user that can't change it.

## The problem it solves

"Works on my machine" becomes one artifact that runs the same on a laptop, in CI and on Fly.io. Done badly,
images are huge (compilers, caches, tests), slow to rebuild (every code edit reinstalls everything), and
risky (root, secrets in layers, unpinned bases).

## How it works

**Layers.** Each instruction (`COPY`, `RUN`) adds a layer, identified by its content. A builder reuses a
cached layer while the instruction and its inputs are unchanged, and rebuilds every layer after the first
change. So: rarely-changing things first.

```text
FROM python slim         ← changes when the base is bumped
COPY pyproject.toml uv.lock
RUN uv sync --no-install-project   ← slow; cached until the lockfile changes
COPY src                 ← changes on every edit
RUN uv sync              ← fast: only installs lexis itself
```

Verified: after editing a source file, the dependency step was `Using cache`.

**Layers are forever.** Deleting a file in a later layer hides it from the final filesystem but the bytes
stay in the earlier layer. Anyone who can pull the image can read every layer, so a `.env` copied and then
deleted is still leaked. Hence `.dockerignore` (it never enters the build context) plus a smoke check.

**Multi-stage builds.** A builder stage has the tools (uv); the runtime stage copies only the result
(`/opt/venv`). Tools never reach production: smaller image, fewer CVEs, nothing to abuse.

**Non-root.** A process running as root inside a container is one kernel or runtime bug away from root on
the host. Lexis runs as UID 10001; the code is root-owned, so the app can't modify it. Numeric `USER` lets
orchestrators verify non-root without reading `/etc/passwd`.

**Pin by digest.** `python:3.13-slim` is a moving tag. `python:3.13.18-slim-trixie@sha256:…` is immutable:
the same bytes every build. Dependabot proposes digest bumps (security fixes) as PRs.

**PID 1 and signals.** Exec form (`CMD ["uvicorn", …]`) makes uvicorn PID 1, so it receives SIGTERM and
shuts down gracefully. Shell form (`CMD uvicorn …`) wraps it in `sh`, which may not forward signals.

**Healthchecks.** The image declares how to probe it. Liveness only (`/health`): a database outage must not
get healthy containers restarted (ADR 0010).

**Vulnerability scanning.** Trivy compares installed OS and language packages with advisory databases.
Gating only on findings *with a fix* keeps the signal actionable.

## How Lexis uses it

- Size: 192 MB per Podman (unpacked), 62 MB per Docker in CI (it reports a smaller, likely compressed,
  figure). Compare sizes from the same tool. Smoke-tested: non-root (uid 10001), no pytest/pip/gcc/uv, no env files anywhere, code not
  writable, `/health` and `/ready` 200, Problem Details on 404.
- The first scan found fixable HIGH CVEs in the base image's **pip** (vendored urllib3, msgpack). The app
  never runs pip, so it's removed from the runtime stage; the gate then passed.

## Pitfalls

- **Podman's default OCI image format drops `HEALTHCHECK`.** Build with `--format docker`, or define the
  check in compose (Lexis does both).
- **Rootless Podman on SELinux can't read bind-mounted context files**
  ([bug 0003](../bugs/0003-selinux-blocks-bind-mounts-in-podman-build.md)); `COPY` works everywhere.
- Checking "no secrets" as the app user misses root-only directories; search the image as root.
- A smoke check can pass for the wrong reason: "code is read-only" passed under compose's `read_only` even
  with a writable venv, so the check runs on the image directly.
- Builder and runtime must share the Python path, or the venv's interpreter symlink breaks.
- `.containerignore` silently overrides `.dockerignore` for Podman.

## Interview check

- *Why multi-stage?* Build tools and caches stay out of the runtime image: smaller and safer.
- *How do you keep rebuilds fast?* Copy dependency manifests and install before copying code.
- *Why not run as root in a container?* Container isolation isn't a security boundary on its own.
- *Tag vs digest?* Tags move; digests are content addresses.

## Further reading

- uv in Docker: https://docs.astral.sh/uv/guides/integration/docker/
- Dockerfile best practices: https://docs.docker.com/build/building/best-practices/
- Podman build `--format`: https://docs.podman.io/en/latest/markdown/podman-build.1.html
- Trivy: https://trivy.dev/
