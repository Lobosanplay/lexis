#!/usr/bin/env bash
# Prove gitleaks reports a Lexis API key with our rule (ADR 0020). Used by CI; works locally:
#
#   scripts/check-gitleaks-rule.sh ./gitleaks       # path to a gitleaks binary
#
# The key is generated now, by the real code, into a temporary directory: no key-shaped string
# is ever committed, so the repository needs no allowlist entry.
set -euo pipefail

GITLEAKS="${1:-gitleaks}"
CONFIG="$(cd "$(dirname "$0")/.." && pwd)/.gitleaks.toml"
LEAK_EXIT=42 # distinct from 1, which gitleaks also uses for errors (e.g. a broken config)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/scan"

uv run --frozen python -c \
  "from lexis.auth.keys import generate_key; print(generate_key().plaintext.get_secret_value())" |
  sed 's/^/LEXIS_KEY=/' >"$work/scan/leaked.env"

status=0
"$GITLEAKS" dir "$work/scan" --config "$CONFIG" --no-banner --redact \
  --exit-code "$LEAK_EXIT" --report-format json --report-path "$work/report.json" || status=$?

if [ "$status" != "$LEAK_EXIT" ]; then
  echo "FAIL gitleaks exited $status, expected $LEAK_EXIT (leak found)" >&2
  exit 1
fi
rules=$(python3 -c 'import json, sys; print(" ".join(sorted({f["RuleID"] for f in json.load(open(sys.argv[1]))})))' "$work/report.json")
if [ "$rules" != "lexis-api-key" ]; then
  echo "FAIL expected only rule lexis-api-key, got: ${rules:-none}" >&2
  exit 1
fi
echo "ok   gitleaks reports a generated Lexis key as lexis-api-key"
