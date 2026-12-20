# Production image of the Lexis API (ADR 0017). Build and run: docs/runbooks/build-and-run-the-image.md
#
#   podman build --format docker -t lexis-api:dev .   (--format docker keeps the HEALTHCHECK)
#   docker build -f Containerfile -t lexis-api:dev .
#
# Images are pinned by version tag *and* digest: a tag can be moved to other content, a digest
# can't. Dependabot (docker ecosystem) proposes updates to both.

# --- uv: only its static binary is used, in the builder ---------------------------------
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

# --- builder: resolve and install into /opt/venv ----------------------------------------
FROM docker.io/library/python:3.13.18-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS builder

COPY --from=uv /uv /usr/local/bin/uv

# Bytecode compiled at build time (faster start); copy instead of hardlink (cache is a mount);
# use the image's Python, never download one; install into a fixed path the runtime copies.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /src

# 1) Dependencies only. These layers are reused until uv.lock or pyproject.toml change, so code
#    edits don't reinstall every library. COPY, not a bind mount: rootless Podman on SELinux
#    hosts can't read bind-mounted context files (bug 0003).
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# 2) The project itself, as a regular (non-editable) package inside the venv, so the runtime
#    stage needs only /opt/venv, not the source tree.
COPY README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- runtime: Python + the venv, nothing else -------------------------------------------
FROM docker.io/library/python:3.13.18-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS runtime

LABEL org.opencontainers.image.title="lexis-api" \
      org.opencontainers.image.description="Lexis bilingual NLP inference API" \
      org.opencontainers.image.source="https://github.com/Lobosanplay/lexis" \
      org.opencontainers.image.licenses="MIT"

# Fixed IDs, so file ownership and runAsNonRoot checks are predictable everywhere.
# The base image's pip (and the wheel ensurepip would reinstall) is never used at runtime; its
# vendored urllib3/msgpack were the only fixable HIGH findings in the first scan. Removed.
RUN groupadd --gid 10001 lexis \
    && useradd --uid 10001 --gid lexis --no-create-home --shell /usr/sbin/nologin lexis \
    && python -m pip uninstall --yes --quiet pip \
    && rm -f /usr/local/lib/python3.13/ensurepip/_bundled/*.whl

# Owned by root and not writable by the app user: a compromised process can't modify the code.
COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LEXIS_ENV=production \
    LEXIS_LOG_FORMAT=json

# An empty, root-owned directory: Settings looks for `.env` in the working directory, and an
# image must never contain one. Configuration comes from the environment only.
WORKDIR /app

USER 10001:10001

EXPOSE 8000

# Liveness only (/health, ADR 0010). Ignored by Podman's default OCI format; compose defines the
# same check, and Fly.io uses fly.toml (M11).
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-m", "lexis.healthcheck"]

# Exec form: uvicorn is PID 1 and receives SIGTERM directly, so shutdown is graceful.
# One process per container; scale with more containers, not workers.
CMD ["uvicorn", "--factory", "lexis.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
