# Concept: containers, compose, volumes, healthchecks and rootless Podman

- **First used in:** issue #6 · `compose.yaml`, `.env.example`, ADR 0006

## In one sentence

A container runs a program from an **image** in an isolated environment, and **compose** describes
several containers (plus their storage, ports and config) in one file you start with one command.

## The problem it solves

Installing Postgres and Redis directly on your laptop means a version tied to your OS, leftover
state, and "works on my machine" differences. Containers give everyone the *same* versions,
disposable and resettable, without touching the system.

## How it works

| Term | Meaning | In Lexis |
| --- | --- | --- |
| **Image** | Read-only template (filesystem + default command), identified by a tag | `postgres:18.7-alpine` |
| **Container** | A running (or stopped) instance of an image; disposable | `lexis_postgres_1` |
| **Volume** | Storage managed by the engine that outlives containers | `lexis_pgdata` |
| **Port publishing** | Maps a host port to a container port | `127.0.0.1:5432 → 5432` |
| **Healthcheck** | Command run inside the container to say "ready", not just "started" | `pg_isready` |
| **Compose project** | All services in `compose.yaml`, namespaced by `name:` | `lexis` |
| **Profile** | Optional group of services, started only when asked | `app`, `mlops` (MLflow), `observability` (later) |

**Lifecycle commands** and what happens to data:

| Command | Containers | Volumes (data) |
| --- | --- | --- |
| `podman compose up -d --wait` | created/started, waits for healthy | created if missing, reused |
| `podman compose stop` | stopped | kept |
| `podman compose down` | removed | **kept** |
| `podman compose down -v` | removed | **deleted** (full reset) |

**Started vs healthy**: Postgres's process starts in milliseconds but needs a few seconds before it
accepts connections. Without healthchecks, an app or test that starts too early gets
`connection refused`. `--wait` blocks until every healthcheck passes.

**Podman vs Docker**: same images and the same CLI shape. Podman has no central daemon and runs
**rootless** (containers run as your user, not root), so a container escape gets your user's
permissions, not root's. `podman compose` is a front-end that calls a *provider*: here podman-compose.

**SELinux** (enforcing on Fedora) labels files. A container can't read a host folder unless it's
relabelled (`:Z` on bind mounts). Named volumes are labelled correctly automatically, which is one
reason Lexis uses them.

## How Lexis uses it

Results recorded on 2026-12-20:

| Check | Result |
| --- | --- |
| `up -d --wait` | both `(healthy)` in about 17 s on the first run (including image pull) |
| Postgres | `PostgreSQL 18.7 … musl`, data in `/var/lib/postgresql/18/docker` |
| Redis without a password | `NOAUTH Authentication required.`; with it, `PONG`; `appendonly yes` |
| Redis process args | `redis-server *:6379`: password not visible |
| Memory limits | 536870912 (512 MB) / 268435456 (256 MB) bytes |
| Ports | `127.0.0.1:5432/6379` open; **LAN IP `:5432/6379` closed** |
| Persistence | row + key survived `down`/`up`; gone after `down -v` |
| Missing password in `.env` | refused to start: `required variable LEXIS_POSTGRES_PASSWORD is missing a value` |
| Docker (CI `compose` job) | same file boots healthy with Docker Compose |

## Pitfalls

- `"5432:5432"` publishes on **all interfaces**: anyone on your Wi-Fi can reach the DB. Use `127.0.0.1:`.
- `down -v` deletes your data. There's no undo.
- Changing `POSTGRES_PASSWORD` in `.env` after the first start does nothing: the image only reads it
  when the data directory is empty. Reset with `down -v`, or `ALTER USER` inside psql.
- Postgres 18 moved its data dir; mounting the old path `/var/lib/postgresql/data` stores data in an
  anonymous volume, so it seems to "disappear".
- `$VAR` vs `$$VAR` in compose: `$VAR` is replaced by compose from `.env` on the host; `$$VAR` reaches
  the container's shell as `$VAR` (used in healthchecks).
- podman-compose prints `-1` after `--wait`; that's not an error ([bug 0001](../bugs/0001-podman-compose-wait-prints-minus-one.md)).

## Interview check

- *Image vs container?* An image is the template; a container is a running instance with its own writable layer.
- *Why do healthchecks matter?* "Process started" isn't "ready to serve"; dependents and tests
  should wait for readiness.
- *Why named volumes?* Data must outlive disposable containers; named volumes are engine-managed
  and avoid host permission and SELinux issues.
- *What does rootless mean, and why does it matter?* The engine and containers run as an unprivileged
  user, which limits the damage from a container escape.

## Further reading

- Compose specification: https://compose-spec.io/
- Podman rootless tutorial: https://github.com/containers/podman/blob/main/docs/tutorials/rootless_tutorial.md
- Postgres image docs (PGDATA in 18+): https://hub.docker.com/_/postgres
- Redis persistence: https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/
