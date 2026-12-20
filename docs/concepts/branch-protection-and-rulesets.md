# Concept: branch protection and repository rulesets

- **First used in:** issue #8 · `.github/rulesets/main.json`, `scripts/apply-ruleset.sh`, ADR 0008

## In one sentence

A ruleset is a server-side policy that GitHub checks on every push and merge to matching branches,
so rules like "only through a PR with green CI" hold no matter what anyone's local setup does.

## The problem it solves

Everything before #8 was advisory: hooks can be skipped and CI results could be ignored. The only
place a rule can't be bypassed is the server that owns the branch.

## How it works

When a ref update arrives (push, merge), GitHub evaluates every active ruleset targeting that ref and
rejects the update if any rule fails, with error `GH013` for pushes or a blocked merge button for PRs.

| Rule | Protects against |
| --- | --- |
| `pull_request` | Unreviewed direct pushes; with `allowed_merge_methods` it also fixes the merge style |
| `required_status_checks` | Merging red or untested code; `strict` also requires the branch to include the latest `main` |
| `non_fast_forward` | Force-pushes that rewrite or erase history |
| `deletion` | Deleting the branch |
| `required_linear_history` | Merge commits (keeps `main` a straight line of squashed changes) |

**Pinning checks to an app** (`integration_id`): anyone with write access can post a commit status
called `test`. Pinning to GitHub Actions (15368) means only a real Actions job can satisfy it.

**Strict checks**: PR A and PR B are both green against old `main`. Merge A, and B's green result is
now stale, because it never ran with A's changes. Strict mode forces B to update and re-run first.

**Squash title**: with `PR_TITLE`, the squashed commit on `main` is always the PR title, which the
title check validates. The old `COMMIT_OR_PR_TITLE` used the commit message for one-commit PRs.

## How Lexis uses it

- Ruleset `protect-main` = `.github/rulesets/main.json` (file and server compared field by field: identical).
- Direct push test (empty commit, so harmless even if accepted):

  ```text
  remote: error: GH013: Repository rule violations found for refs/heads/main.
  remote: - Changes must be made through a pull request.
  remote: - 6 of 6 required status checks are expected.
   ! [remote rejected] HEAD -> main (push declined due to repository rule violations)
  ```

  The local hooks **passed** (the commit was made on a non-`main` branch). Only the server stopped it.
- PR-title test: this PR (#19) was opened with a non-conventional title, so its merge state was
  `BLOCKED`; after fixing the title it became mergeable (see the PR).

## Pitfalls

- Required check names must match job names exactly; rename a job and PRs wait forever for a check that never comes.
- A check that only runs on some events (e.g. only on `pull_request`) is fine as a PR requirement, but
  pushes can't satisfy it, which is intended.
- Path filters on workflows plus required checks = a PR that never gets the check. Don't add path filters
  to required workflows.
- Admin bypass silently turns rules into suggestions for admins.
- UI edits drift from the JSON file; re-apply or re-compare.

## Interview check

- *Why isn't a pre-commit hook enough?* It's local and optional; protection must be enforced where
  the branch lives.
- *What does "require branches to be up to date" prevent?* Semantic merge conflicts: two changes that
  pass separately but break together.
- *Why keep the ruleset in the repo?* It's reviewable and reproducible, and the file is the documentation (configuration as code).

## Further reading

- About rulesets: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets
- Available rules: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets
- REST API for rulesets: https://docs.github.com/en/rest/repos/rules
