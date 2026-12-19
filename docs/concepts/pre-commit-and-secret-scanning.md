# Concept: git hooks, pre-commit and secret scanning

- **First used in:** issue #4 · `.pre-commit-config.yaml`, ADR 0004

## In one sentence

Git hooks are scripts git runs at fixed moments (before a commit, on the message, before a push).
The pre-commit framework manages them so bad code, bad messages and secrets never enter history.

## The problem it solves

Once a commit is pushed, its content is effectively public forever: clones, forks, caches and
scrapers that hunt for keys within minutes. Deleting the file in a later commit does **not**
remove it from history. Catching mistakes *before* the commit is cheap; afterwards it's expensive.

## How it works

Git looks for executables in `.git/hooks/`. `uv run pre-commit install` writes small scripts there
that call pre-commit, which reads `.pre-commit-config.yaml` and runs each hook on the **staged** files.

```text
git commit ──► pre-commit stage ──► commit-msg stage ──► commit created
                (files)              (message)
git push   ──► pre-push stage (pyright + pytest --cov) ──► push sent
```

- Any hook exiting non-zero **aborts** the action.
- Fixer hooks (whitespace, ruff format) **modify files and still fail**, so you review the change,
  `git add` it and commit again. This is intentional: nothing is changed silently.
- `.git/hooks` is not versioned, so each clone must run `uv run pre-commit install` once.

**How gitleaks finds secrets**: a large set of rules, each a regex for a known credential format
(GitHub tokens start with `ghp_` followed by 36 characters; AWS key IDs start with `AKIA`; PEM private
key headers) plus an **entropy** check (random-looking strings). It prints a `RuleID`
and redacts the secret in its output.

## How Lexis uses it

Every hook was proven against a case it should block, in a throwaway copy of the repo:

| # | Attempt | Result |
| --- | --- | --- |
| 1 | File with a fake GitHub token (generated at runtime) | `Detect hardcoded secrets … Failed`, `RuleID: github-pat`, `leaks found: 1` |
| 2 | Fake RSA private key file | Blocked twice: `detect private key` **and** gitleaks |
| 3 | 1 MB `model.onnx` | `model.onnx (1024 KB) exceeds 500 KB.` |
| 4 | `x = 1   ` (trailing spaces) | `Fixing src/lexis/ws.py`; commit stopped, file cleaned |
| 5 | Message `added stuff` | `[Bad commit message] >> added stuff`; the same change with `feat: …` passed |
| 6 | Commit on `main` | `don't commit to branch … Failed` |
| 7 | Push with untested modules | `pytest + coverage gate … Failed` (50% < 85%) |

The first real run also fixed trailing whitespace in three of our own templates.

```bash
uv run pre-commit install                       # once per clone (all 3 stages)
uv run pre-commit run --all-files               # run commit-stage hooks on everything
uv run pre-commit run --hook-stage pre-push --all-files
uv run pre-commit autoupdate                    # bump pinned hook repos (review the diff!)
```

## If a secret is ever committed or pushed

1. **Rotate/revoke it first.** Assume it's compromised the moment it's pushed. This is the only step
   that actually protects you.
2. Remove it from the code and load it from the environment (`.env`, Fly secrets).
3. If pushed, rewrite history (`git filter-repo`) **and** still treat it as leaked. Forks and caches keep copies.
4. Record it in `docs/bugs/` (what leaked, how, how it was rotated, which hook or rule would have stopped it).

## Pitfalls

- Testing a hook in a state where it can't run (for example a branch without the config) gives a
  misleading "failure". This happened once in this issue; see the devlog.
- `git commit --no-verify` skips everything. It's forbidden here, and CI re-runs the checks.
- Putting realistic sample keys in docs or tests. Use obvious placeholders (`<token>`).
- A second pinned copy of a tool in hooks (version drift). Lexis runs tools through `uv run --frozen`.

## Interview check

- *Why isn't deleting a leaked key from the repo enough?* Git history, forks and caches keep it;
  only rotation makes the leaked value useless.
- *Why run fast checks on commit and slow ones on push?* Slow commit hooks get bypassed; push is
  the last local gate before code is shared.
- *If hooks can be bypassed, why have them?* Fast feedback and fewer CI round-trips; CI is the
  enforcement, hooks are the convenience.

## Further reading

- pre-commit: https://pre-commit.com/
- gitleaks: https://github.com/gitleaks/gitleaks
- Conventional Commits: https://www.conventionalcommits.org/
- GitHub, removing sensitive data: https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository
