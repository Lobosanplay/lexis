# Runbook: local services (Postgres + Redis)

Requires Podman with podman-compose (`sudo dnf install podman-compose`) or Docker with Compose v2.
Replace `podman` with `docker` in every command if you use Docker.

## First-time setup

```bash
cp .env.example .env            # then set real local passwords:
sed -i "s/^LEXIS_POSTGRES_PASSWORD=.*/LEXIS_POSTGRES_PASSWORD=$(openssl rand -hex 16)/" .env
sed -i "s/^LEXIS_REDIS_PASSWORD=.*/LEXIS_REDIS_PASSWORD=$(openssl rand -hex 16)/" .env
chmod 600 .env
podman compose up -d --wait     # prints "-1" per container: harmless (bug 0001)
podman ps                       # both should say (healthy)
```

## How the app reads these values

`lexis.core.settings.Settings` reads the same `.env` (from the **current directory**, so run commands
from the repo root). Real environment variables override it. Every variable is documented in
`.env.example`; see ADR 0007.

## Daily use

| Task | Command |
| --- | --- |
| Start / ensure running | `podman compose up -d --wait` |
| Stop (keep data) | `podman compose stop` |
| Remove containers (keep data) | `podman compose down` |
| **Reset all data** | `podman compose down -v` (irreversible) |
| Logs | `podman compose logs -f postgres` |
| Status | `podman compose ps` |
| Also run the API as a container | `podman compose --profile app up -d --wait --build` ([runbook](build-and-run-the-image.md)) |
| Also run MLflow (training) | `podman compose --profile mlops up -d --wait` ([runbook](track-experiments-with-mlflow.md)) |

## Connect

```bash
set -a; . ./.env; set +a
podman exec -it -e PGPASSWORD="$LEXIS_POSTGRES_PASSWORD" lexis_postgres_1 \
  psql -h 127.0.0.1 -U "$LEXIS_POSTGRES_USER" -d "$LEXIS_POSTGRES_DB"
podman exec -it -e REDISCLI_AUTH="$LEXIS_REDIS_PASSWORD" lexis_redis_1 redis-cli
```

From the host (e.g. a GUI client): `127.0.0.1:5432` and `127.0.0.1:6379` with the `.env` credentials.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `required variable LEXIS_… is missing a value` | `.env` missing or incomplete | `cp .env.example .env` and fill it in |
| `address already in use` on 5432/6379 | Another Postgres/Redis running on the host | Stop it, or set `LEXIS_POSTGRES_PORT=5433` in `.env` |
| `password authentication failed` after editing `.env` | Postgres only reads the password when the volume is empty | `podman compose down -v` (loses data), or `ALTER USER lexis PASSWORD '…'` |
| Container `unhealthy` | Check `podman compose logs <service>` | Often memory: check `mem_limit` and `free -h` |
| `-1` printed after `up --wait` | podman-compose prints `podman wait` exit codes | Harmless (bug 0001) |
| `short-name resolution` prompt | Image name without a registry | Keep the fully qualified `docker.io/library/…` names |

## Upgrading images

- **Minor/patch** (e.g. `18.7` → `18.8`, `8.12` → `8.14`): Dependabot opens a PR; merge, then
  `podman compose pull && podman compose up -d --wait`. Data is compatible.
- **Postgres major** (18 → 19): **not** an image swap (Dependabot ignores it). Dump first, then reset:

  ```bash
  set -a; . ./.env; set +a
  podman exec -e PGPASSWORD="$LEXIS_POSTGRES_PASSWORD" lexis_postgres_1 \
    pg_dumpall -h 127.0.0.1 -U "$LEXIS_POSTGRES_USER" > /tmp/lexis-backup.sql
  # edit the tag in compose.yaml, then:
  podman compose down -v && podman compose up -d --wait
  podman exec -i -e PGPASSWORD="$LEXIS_POSTGRES_PASSWORD" lexis_postgres_1 \
    psql -h 127.0.0.1 -U "$LEXIS_POSTGRES_USER" -d postgres < /tmp/lexis-backup.sql
  ```

  Record it in an ADR (it changes ADR 0006).
