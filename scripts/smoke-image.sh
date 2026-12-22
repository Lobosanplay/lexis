#!/usr/bin/env bash
# Smoke-test the running `api` compose service (ADR 0017). Used by CI; works locally too.
#
#   podman compose --profile app up -d --wait && scripts/smoke-image.sh podman
#   docker compose --profile app up -d --wait && scripts/smoke-image.sh docker
#
# Checks behaviour the contract tests can't see from the files: the image actually serves,
# runs as non-root, contains no build/dev tools or env files, and can't modify its own code.
set -euo pipefail

ENGINE="${1:-docker}"
BASE_URL="http://127.0.0.1:8000"
IMAGE="lexis-api:dev"

exec_api() { "$ENGINE" compose --profile app exec -T api "$@"; }
pass() { echo "ok   $*"; }
fail() {
  echo "FAIL $*" >&2
  exit 1
}

# Migrations ship inside the image and run from it (ADR 0019); the app never migrates itself.
# On a fresh database (always, in CI) /ready must first refuse: the schema isn't at head.
if ! exec_api python -m lexis.db.migrate current | grep -q '(head)'; then
  body=$(curl -s "$BASE_URL/ready")
  grep -q '"SchemaNotAtHeadError"' <<<"$body" || fail "unmigrated /ready did not report the schema: $body"
  pass "GET /ready before migrating -> 503 SchemaNotAtHeadError"
fi
exec_api python -m lexis.db.migrate upgrade || fail "migrations failed inside the image"
exec_api python -m lexis.db.migrate current | grep -q '(head)' || fail "not at head after upgrade"
pass "migrations run inside the image (at head)"

for path in /health /ready; do
  status=$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL$path")
  [ "$status" = 200 ] || fail "GET $path returned $status"
  pass "GET $path -> 200"
done

headers=$(curl -s -D - -o /dev/null "$BASE_URL/nope")
grep -qi '^content-type: application/problem+json' <<<"$headers" || fail "404 is not Problem Details"
grep -qi '^x-request-id: ' <<<"$headers" || fail "no X-Request-ID header"
pass "GET /nope -> Problem Details with X-Request-ID"

uid=$(exec_api id -u | tr -d '\r')
[ "$uid" != 0 ] || fail "runs as root"
pass "runs as uid $uid (non-root)"

if exec_api python -c "import pytest" >/dev/null 2>&1; then fail "dev dependency pytest is installed"; fi
pass "no dev dependencies (pytest absent)"

# The runtime/training boundary (ADR 0025): none of the training stack may reach the image.
for module in torch transformers datasets sklearn accelerate onnx mlflow training; do
  if exec_api python -c "import $module" >/dev/null 2>&1; then fail "training module $module is importable"; fi
done
pass "no training stack (torch, transformers, datasets, sklearn, accelerate, onnx, mlflow, training)"

if exec_api python -m pip --version >/dev/null 2>&1; then fail "pip is installed"; fi
pass "no pip"

for tool in gcc cc uv; do
  if exec_api sh -c "command -v $tool" >/dev/null 2>&1; then fail "$tool is present in the image"; fi
done
pass "no compilers or uv"

# Searched in the image as root: the app user can't read root-only directories like /root.
env_files=$("$ENGINE" run --rm --user 0 --entrypoint sh "$IMAGE" \
  -c 'find / -xdev \( -name ".env" -o -name ".env.*" \) -print')
[ -z "$env_files" ] || fail "env files in the image: $env_files"
pass "no .env files anywhere in the image"

# Checked on the image without compose's read_only flag, so it tests file ownership itself.
if "$ENGINE" run --rm --entrypoint sh "$IMAGE" -c 'touch /opt/venv/tampered' >/dev/null 2>&1; then
  fail "the app user can modify its own code"
fi
pass "code is not writable by the app user"

echo "image smoke test passed"
