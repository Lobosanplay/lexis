# Runbook: build and run the API image

## When to use this

You want to run Lexis as it runs in production (container, non-root, JSON logs), check an image change
locally before CI, or update the base image.

## Before you start

- `cp .env.example .env` done, with local passwords (see [local services](local-services.md)).
- Port 8000 free (stop any `uvicorn --reload` you have running).
- A few hundred MB of free disk: `df -h ~`. Builds and the Trivy database need space.

## Steps

1. **Build and start the whole stack** (Postgres, Redis, API):

   ```bash
   podman compose --profile app up -d --wait --build
   ```

   `--build` rebuilds the image from the Containerfile; omit it to reuse the last build.

2. **Migrate the database** from inside the image (the app never migrates itself, ADR 0019):

   ```bash
   podman compose --profile app exec -T api python -m lexis.db.migrate upgrade
   ```

   Until then `/ready` is 503 with `SchemaNotAtHeadError`. The smoke test below does this step too.

3. **Smoke-test it** (the same checks CI runs):

   ```bash
   scripts/smoke-image.sh podman
   ```

4. **Use it:** `curl -i localhost:8000/health`, docs at http://127.0.0.1:8000/docs. Logs are JSON:
   `podman compose --profile app logs -f api`.

4. **Build the image alone** (no compose):

   ```bash
   podman build --format docker -t lexis-api:dev .   # --format docker keeps the HEALTHCHECK
   podman images lexis-api:dev                        # size
   ```

5. **Scan it** like CI (Trivy 0.77.0, checksum-verified; cache in `/tmp` to spare your disk):

   ```bash
   mkdir -p /tmp/trivy && cd /tmp/trivy
   curl -fsSLO https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz
   echo "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6  trivy_0.77.0_Linux-64bit.tar.gz" | sha256sum --check
   tar -xzf trivy_0.77.0_Linux-64bit.tar.gz trivy
   podman save -o img.tar lexis-api:dev
   ./trivy image --cache-dir /tmp/trivy/cache --input img.tar --scanners vuln \
     --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1
   ```

## Verify

`scripts/smoke-image.sh podman` ends with `image smoke test passed`, and `podman ps` shows
`lexis_api_1 … (healthy)`.

## Roll back

`podman compose --profile app down` stops everything (add `-v` to also delete database volumes).
Revert the Containerfile change and rebuild.

## Updating the base image

Dependabot proposes tag + digest bumps weekly. To do it by hand:

```bash
skopeo inspect --format '{{.Digest}}' docker://docker.io/library/python:3.13.18-slim-trixie
```

Replace the digest in **both** `FROM` lines (builder and runtime must match; a contract test checks it).

**ghcr.io images (uv) get no cooldown.** Docker Hub reports when a tag was published, so Dependabot waits
7 days; ghcr.io doesn't, so Dependabot proposes uv bumps immediately (it says "Cooldown could not be
applied" in the PR). Before merging a uv bump, check the release date on
https://github.com/astral-sh/uv/releases and wait until it is 7+ days old. uv **minor** bumps are ignored
by Dependabot (breaking in 0.x): upgrade them deliberately, changing the image tag + digest, `UV_VERSION`
in `.github/workflows/ci.yml` and the `uv_build` constraint in `pyproject.toml` together.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Permission denied` reading a context file during build | SELinux and a bind mount | Use `COPY` ([bug 0003](../bugs/0003-selinux-blocks-bind-mounts-in-podman-build.md)) |
| `HEALTHCHECK is not supported for OCI image format` | Podman's default format | Build with `--format docker`; compose's healthcheck works regardless |
| API container exits: `placeholder secret values are not allowed in production` | Image run outside compose with `.env.example` values | Compose sets `LEXIS_ENV=development`; with `podman run`, pass real secrets or `-e LEXIS_ENV=development` |
| `/ready` 503 | Postgres/Redis not reachable by service name | Check `LEXIS_POSTGRES_HOST=postgres` and that both services are healthy |
| `/ready` 503, `schema`: `SchemaNotAtHeadError` | Database not migrated to this image's head | Step 2; see [database migrations](database-migrations.md) |
| Container still runs the old code after `up --build` | Seen once with podman-compose (#38): the running container wasn't replaced | `podman compose --profile app build api && podman compose --profile app up -d --wait --force-recreate api` |
| Port 8000 already in use | A host `uvicorn` is running | Stop it, or run only one of the two |
| `no space left on device` | Disk full (images, build cache, Trivy DB) | `podman system df`; remove dangling images you created (`podman images --filter dangling=true`); keep Trivy's cache in `/tmp` |
| Trivy gate fails | A fixable HIGH/CRITICAL | Bump the package (`uv lock --upgrade-package X`) or the base digest; if it's in something the app doesn't need, remove it (as with pip) |
| `-1` lines from `podman compose up --wait` | Known podman-compose quirk | Harmless ([bug 0001](../bugs/0001-podman-compose-wait-prints-minus-one.md)) |

## Related

- ADR 0017 · [Container images concept](../concepts/container-images-for-python.md) · [CI failures](ci-failures.md)
