#!/usr/bin/env bash
# Create or update a repository ruleset from a JSON file (ADR 0008).
# Usage: scripts/apply-ruleset.sh [ruleset.json] [owner/repo]
# Needs `gh` logged in as a repo admin. Idempotent: matches the existing ruleset by name.
set -euo pipefail

file="${1:-.github/rulesets/main.json}"
repo="${2:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
name="$(jq -er .name "$file")"

existing_id="$(gh api "repos/$repo/rulesets" --jq ".[] | select(.name == \"$name\") | .id")"

if [[ -n "$existing_id" ]]; then
  gh api --method PUT "repos/$repo/rulesets/$existing_id" --input "$file" --jq '"updated ruleset \(.name) (id \(.id))"'
else
  gh api --method POST "repos/$repo/rulesets" --input "$file" --jq '"created ruleset \(.name) (id \(.id))"'
fi
