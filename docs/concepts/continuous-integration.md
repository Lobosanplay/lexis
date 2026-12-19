# Concept: continuous integration with GitHub Actions

- **First used in:** issue #5 · `.github/workflows/ci.yml`, `.github/workflows/pr-title.yml`, `.github/dependabot.yml`, ADR 0005

## In one sentence

CI automatically builds and checks every change on a clean machine, so "it works on my laptop"
becomes "it works from a fresh checkout", and nothing reaches `main` without passing.

## The problem it solves

Local checks depend on each developer's setup and discipline: hooks not installed, a different
tool version, a forgotten test run. CI is identical every time and can't be skipped. Once checks
are *required* (#8), it becomes the gate for merging.

## How it works

| Term | Meaning | In Lexis |
| --- | --- | --- |
| **Workflow** | YAML file in `.github/workflows/` | `ci.yml`, `pr-title.yml` |
| **Event / trigger** | What starts it (`on:`) | PRs, pushes to `main`, manual |
| **Job** | Independent unit on its own fresh VM; jobs run in parallel | `lint`, `typecheck`, `test`, `secrets` |
| **Step** | A shell command (`run:`) or a reusable **action** (`uses:`) | `uv sync --locked`, `actions/checkout` |
| **Runner** | The VM (`ubuntu-latest`), destroyed after the job | Clean state every time |
| **Cache** | Saved files restored between runs by key | uv cache, managed Python, `~/.cache/pre-commit` |
| **Status check** | A job's pass/fail shown on the PR; can be *required* | Names like `test (pytest + coverage)` |

**Security model**: a workflow runs third-party code (actions) with a `GITHUB_TOKEN`. So Lexis:

- grants minimal `permissions` (`contents: read`) and sets `persist-credentials: false`;
- pins actions to **commit SHAs**, because a tag like `v7` can be re-pointed to malicious code
  (the 2025 tj-actions attack stole secrets from thousands of repos this way);
- verifies downloaded binaries with a pinned SHA-256 (gitleaks);
- audits workflows with **zizmor**;
- lets Dependabot propose updates only after a **7-day cooldown**, because compromised releases
  are usually detected and pulled within days.

## How Lexis uses it

**First green run (PR #14)**: all 5 checks passed. The logs confirmed real work:
`gitleaks.tar.gz: OK` (checksum), `6 commits scanned … no leaks found`, `3 passed`, coverage 100%,
pyright `0 errors`.

**Deliberate red run (draft PR #15, closed)**: a throwaway branch pushed with `--no-verify`
(the one sanctioned exception, ADR 0005) containing `import os` (unused) and `assert 1 + 1 == 3`,
titled `Deliberately red CI run`:

| Check | Result | Exact reason |
| --- | --- | --- |
| conventional PR title | fail | `No release type found in pull request title "Deliberately red CI run"` |
| lint (pre-commit) | fail | ruff check: `Found 1 error (1 fixed…)`, `files were modified by this hook`, diff `-import os` |
| typecheck (pyright) | fail | `Import "os" is not accessed (reportUnusedImport)` |
| test (pytest + coverage) | fail | `FAILED tests/unit/test_ci_red.py::test_deliberately_fails - assert (1 + 1) == 3` |
| secrets | pass | Correct: nothing secret was added |

**Why history scanning matters** (proved locally in a throwaway repo, not pushed): commit 1 adds a
token, commit 2 replaces it with `os.environ[...]`.
`gitleaks dir` (current files, like the hook) → `no leaks found`.
`gitleaks git` (history, like CI) → `2 commits scanned … leaks found: 1`.

**Why the PR title is checked**: with squash merging, the branch's commits are discarded and the
PR title becomes the single commit on `main`. The local commit-msg hook never sees that title.

## Pitfalls

- Pushing workflow files needs a token with the `workflow` scope. Without it you get
  `refusing to allow an OAuth App to create or update workflow … without workflow scope`.
  Fix: `gh auth refresh -h github.com -s workflow`.
- Hooks that depend on local context (`no-commit-to-branch`) misbehave in CI; skip them there explicitly.
- A green check isn't proof the job did anything. Read the log once (e.g. "N commits scanned").
- Renaming a job breaks required-check settings that reference the old name.
- `pull_request_target` and untrusted input in `run:` (`${{ github.event.pull_request.title }}`) are classic
  injection holes; zizmor flags them.

## Interview check

- *Why pin actions by SHA?* Tags are mutable; a compromised maintainer can move a tag and inject
  code into every workflow that uses it. A SHA identifies immutable content.
- *Why run CI if you already have pre-commit hooks?* Hooks are optional and local; CI is uniform
  and can be required for merging.
- *What does `permissions: contents: read` protect against?* A compromised step can't push code,
  create releases or modify issues with the workflow token.
- *Why scan git history for secrets, not just the files?* Deleting a secret doesn't remove it from
  history; anyone who clones the repo can recover it.

## Further reading

- GitHub Actions docs: https://docs.github.com/en/actions
- Security hardening for Actions: https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions
- zizmor audits: https://docs.zizmor.sh/audits/
- Dependabot cooldown: https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference#cooldown-
