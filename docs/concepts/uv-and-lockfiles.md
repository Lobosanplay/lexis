# Concept: uv, lockfiles, dependency groups and the src layout

- **First used in:** issue #1 · `pyproject.toml`, `uv.lock`, `.python-version`, `src/lexis/__init__.py`

## In one sentence

uv is a single fast tool that installs the right Python, creates the virtual environment and
resolves dependencies into a lockfile, so every machine gets exactly the same environment.

## The problem it solves

Without it you juggle `pyenv` (Python versions), `venv` (isolation), `pip` (install) and
`pip-tools`/Poetry (pinning). The classic failure is "works on my machine": `requirements.txt`
says `fastapi>=0.110`, and your laptop and CI end up resolving different versions.

## How it works

| File | Role | Committed? |
| --- | --- | --- |
| `pyproject.toml` | What you **want**: project metadata, version ranges, dependency groups, build backend | yes |
| `uv.lock` | What you **get**: every package, including transitive ones, at an exact version with hashes, for every platform | yes |
| `.python-version` | Which interpreter uv uses for this project (`3.13`) | yes |
| `.venv/` | The actual installed environment, built from the lockfile | **no** (gitignored) |

Key commands:

```bash
uv python install 3.13     # download a managed CPython (doesn't touch the system Python)
uv add fastapi             # add a runtime dep → updates pyproject.toml AND uv.lock
uv add --group dev ruff    # add to a dependency group
uv lock                    # re-resolve the lockfile from pyproject.toml
uv sync                    # make .venv match uv.lock exactly (adds AND removes packages)
uv sync --locked           # same, but fail if uv.lock is out of date (use in CI)
uv run <cmd>               # run inside the project env (auto-syncs first)
```

**Dependency groups** (PEP 735, `[dependency-groups]`) are named sets of dependencies that are
not part of the published package. Lexis uses:

- `dev`: tooling (ruff, pyright, pytest). Installed by default because of
  `[tool.uv] default-groups = ["dev"]`.
- `training`: transformers, datasets, scikit-learn… plus one of `torch-cuda` / `torch-cpu` (the same
  torch, two builds; [details](pytorch-builds-and-dependency-isolation.md)). Opt-in with
  `uv sync --group training --group torch-cuda`, so the runtime and the production image never pull
  in gigabytes of ML libraries.

**The src layout** puts code in `src/lexis/` instead of `lexis/` at the root. Python then can't
accidentally import your working directory. Tests run against the *installed* package (uv installs
it in editable mode), which catches packaging mistakes early.

**Single-source version**: `src/lexis/__init__.py` reads `importlib.metadata.version("lexis")`,
so the version exists only in `pyproject.toml`.

## How Lexis uses it

- Python is pinned to `>=3.13` (`requires-python`) and `3.13` (`.python-version`). The machine's
  system Python is 3.14; uv installed a separate 3.13.18 under `~/.local`.
- The build backend is `uv_build`, which ships with uv and is small and fast.
- CI (issue #5) will run `uv sync --locked`, so a PR that edits `pyproject.toml` without
  updating `uv.lock` fails.

## Pitfalls

- Editing `pyproject.toml` by hand and forgetting `uv lock` means the lockfile is stale.
  Prefer `uv add` / `uv remove`.
- Committing `.venv/` (it's gitignored) or **not** committing `uv.lock` (always commit it for apps).
- Running a plain `python` instead of `uv run python` may pick up the system 3.14 and the wrong packages.
- `uv init` fills `authors` from your git config, **including your email**. Check it before
  publishing. Lexis keeps only the name.

## Interview check

- *Why commit a lockfile if `pyproject.toml` already lists dependencies?* The file lists ranges;
  the lockfile pins exact versions and hashes for reproducible, tamper-evident installs.
- *Dependency groups vs optional extras?* Extras (`[project.optional-dependencies]`) are published
  and installable by users (`pip install lexis[x]`). Groups are local development sets that are never
  published.
- *Why the src layout?* It stops tests from importing the source tree by accident, so packaging
  bugs show up locally.

## Further reading

- uv docs: https://docs.astral.sh/uv/
- PEP 735 (dependency groups): https://peps.python.org/pep-0735/
- Packaging guide on src vs flat layout: https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/
