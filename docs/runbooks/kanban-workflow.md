# Runbook: Kanban workflow (issue → branch → PR → squash)

The rules are in AGENTS.md §5–6; enforcement is in ADR 0008 (ruleset `protect-main`).

## 1. Pick work

```bash
gh issue list --milestone "M0 – Project setup"     # or the current milestone
```

Every `ROADMAP.md` checkbox is an issue. Create the next milestone's issues when the current one is nearly done.

## 2. Branch

```bash
git switch main && git pull --ff-only
git switch -c feat/<issue#>-short-name             # fix/…, docs/…, chore/…, ci/…
```

Committing on `main` is blocked locally (`no-commit-to-branch`), and pushing to it is blocked on GitHub.

## 3. Work

Test first, then code, then docs (AGENTS.md §8). Commit with Conventional Commits; the hooks check it.

## 4. Open the PR

```bash
git push -u origin HEAD
gh pr create --title "feat: short lowercase summary" --body "Closes #<issue#> …"
```

- **The PR title becomes the commit on `main`** (squash, `PR_TITLE`). Make it a good Conventional Commit.
- Fill in the PR template's docs checklist.

## 5. Wait for checks (all 6 required)

`lint`, `typecheck`, `test`, `compose`, `secrets`, `conventional PR title`.

```bash
gh pr checks --watch
```

Red? See `docs/runbooks/ci-failures.md`. **Behind `main`** (strict mode)?

```bash
gh pr update-branch            # merges main into the branch; CI re-runs
```

## 6. Merge (owner)

```bash
gh pr merge --squash --auto    # merges automatically once checks are green
```

Or "Squash and merge" in the UI. The branch is deleted automatically. Then locally:

```bash
git switch main && git pull --ff-only
git diff --quiet <old-branch> main && git branch -D <old-branch>   # squash merges look "unmerged" to git
```

## Dependabot PRs

Weekly, titled `ci: …` / `build: …`, with a 7-day cooldown. Read the changelog link in the PR, wait
for green, then `gh pr merge <n> --squash --auto`. Postgres majors are ignored on purpose
(`docs/runbooks/local-services.md`).

## Changing the protection itself

```bash
# edit .github/rulesets/main.json in a PR, then:
scripts/apply-ruleset.sh
# verify the file matches GitHub:
norm='{name,target,enforcement,bypass_actors,conditions,rules:(.rules|sort_by(.type)|map(if .parameters.required_status_checks then .parameters.required_status_checks|=sort_by(.context) else . end))}'
id=$(gh api repos/Lobosanplay/lexis/rulesets --jq '.[]|select(.name=="protect-main").id')
diff <(jq -S "$norm" .github/rulesets/main.json) <(gh api "repos/Lobosanplay/lexis/rulesets/$id" | jq -S "$norm") && echo identical
```

## Emergency (CI broken and blocking a critical fix)

1. Prefer fixing CI in a PR, since required checks also run on that PR.
2. If impossible: set `"enforcement": "disabled"` in the JSON, run `scripts/apply-ruleset.sh`, merge the
   fix, set it back to `"active"` and re-apply **immediately**.
3. Record it in `docs/bugs/` (what broke, why the bypass was needed, when protection was restored).
