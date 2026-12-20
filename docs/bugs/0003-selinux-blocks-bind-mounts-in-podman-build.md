# 0003: `RUN --mount=type=bind` can't read build-context files under rootless Podman on SELinux

<!-- Required sections are checked by tests/contract/test_docs.py. -->

- **Date found:** 2026-12-20 · **Date fixed:** 2026-12-20
- **Severity:** medium (the image didn't build locally)
- **Area:** infra (container build)
- **Issue/PR:** #27
- **Resolution:** fixed
- **Fix commit:** see PR for #27

## Symptom

The first `podman build` of the Containerfile failed at the dependency step:

```text
[2/3] STEP 5/8: RUN --mount=type=cache,target=/root/.cache/uv --mount=type=bind,source=uv.lock,target=uv.lock --mount=type=bind,source=pyproject.toml,target=pyproject.toml uv sync --locked --no-dev --no-install-project
error: failed to open file `/src/pyproject.toml`: Permission denied (os error 13)
```

## How to reproduce

On Fedora (SELinux enforcing) with rootless Podman 5.8, build a Containerfile that bind-mounts a context
file into a `RUN` step: `RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml cat pyproject.toml`.

## Root cause

SELinux, confirmed rather than guessed:

```text
$ getenforce
Enforcing
$ ls -Z pyproject.toml
unconfined_u:object_r:user_home_t:s0 pyproject.toml
audit: AVC avc: denied { read } … name="pyproject.toml" scontext=system_u:system_r:container_t:s0:c66,c240 tcontext=unconfined_u:object_r:user_home_t:s0
```

Files in the home directory are labelled `user_home_t`. Processes in a build container run as `container_t`,
which SELinux policy doesn't allow to read `user_home_t`. A bind mount exposes the host file *with its host
label*. `COPY` doesn't have this problem: it copies the bytes into the image layer, where they get a
container label. Docker on GitHub's Ubuntu runners (no SELinux) would have built the original version fine.

## Fix

Replaced the two bind mounts with `COPY pyproject.toml uv.lock ./` before the dependency `RUN`. Layer caching
is unchanged: the `COPY` layer only changes when those two files do, so code edits still reuse the installed
dependencies (verified: after editing a source file, the `uv sync --no-install-project` step was `Using cache`).

Rejected: Podman's `relabel=shared` mount option (Docker rejects unknown mount options, so the Containerfile
would no longer be portable); `chcon` on the project files (a host change every developer would need);
disabling SELinux (no).

## Regression test

The CI `image` job builds with Docker, and the local runbook builds with Podman; the Containerfile now uses
no bind mounts. `tests/contract/test_container.py` reads the Containerfile on every run (the build itself is
checked by the CI job, not pytest).

## Prevention

- Prefer `COPY` over `--mount=type=bind` for build-context files when the build must work with rootless
  Podman on SELinux hosts (Fedora, RHEL). Cache mounts (`type=cache`) are fine: they are container storage,
  not host files.
- When a container gets `Permission denied` on Fedora, check the audit log for an AVC denial first.

## Lessons / concepts

- [Container images for Python](../concepts/container-images-for-python.md): layers, `COPY` vs mounts.
