# 0008: Protect `main` with a repository ruleset kept as code

- **Status:** accepted
- **Date:** 2026-12-20
- **Issue/PR:** #8
- **Amends:** ADR 0005 (squash commit title now always comes from the PR title)

## Context

Until now nothing on GitHub stopped a direct push, a force-push, or a merge with red CI. Local hooks
can be skipped, and a push from a non-`main` branch (`git push origin HEAD:main`) passes all of them.
We also found that the repo's squash setting `COMMIT_OR_PR_TITLE` uses the **commit message** for
single-commit PRs, so the PR-title check (ADR 0005) wasn't guarding what landed on `main`
(e.g. `… (#7) (#18)`).

## Decision

**Ruleset `protect-main`** (id 30055762) on the default branch, stored in
`.github/rulesets/main.json` and applied with `scripts/apply-ruleset.sh` (create or update by name):

| Rule | Setting |
| --- | --- |
| `deletion` | `main` can't be deleted |
| `non_fast_forward` | no force-push |
| `required_linear_history` | no merge commits |
| `pull_request` | squash only; 0 approvals; review threads must be resolved |
| `required_status_checks` | 6 checks, **strict** (branch must be up to date), pinned to the GitHub Actions app (`integration_id` 15368) |

- **No bypass actors**: the rules apply to the owner too. Emergency procedure: temporarily set
  `enforcement` to `disabled` (audited), fix, re-apply (runbook).
- `required_reviewers: []` and `require_extra_approval_for_unattributed_changes: true` are GitHub
  defaults written out so the file matches the server exactly; both are inactive with 0 approvals.
- **Repo settings**: `squash_merge_commit_title = PR_TITLE`, `squash_merge_commit_message =
  COMMIT_MESSAGES`, `allow_auto_merge = true`.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| Classic branch protection | Older model; rulesets layer, export as JSON and support evaluate mode |
| Configure by clicking in Settings | No record or review; the JSON file is reviewable and re-appliable |
| Terraform / Probot settings app | Extra tooling for one ruleset |
| 1 required approval | GitHub doesn't let authors approve their own PRs; it would block every merge |
| Non-strict status checks | Two green PRs can still break `main` together |
| Admin bypass | Makes the protection optional for the person most likely to rush |
| Real force-push test | If the rule were broken it would rewrite `main`; the direct-push rejection plus the API listing prove enforcement without that risk |

## Consequences

- Renaming a CI job or adding a required check means editing `main.json` and re-applying, in the same PR.
- Strict mode means a PR behind `main` must be updated (`gh pr update-branch`) and CI re-run before merge.
- Every change, including Dependabot's, goes through a PR with green CI. Auto-merge makes that low-effort.
- If the file and GitHub drift (someone edits in the UI), re-run the comparison in the runbook.
- Applying rulesets needs a `gh` token with repo admin rights.
