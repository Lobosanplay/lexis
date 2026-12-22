# Concept: data versioning with DVC

- **First used in:** issue #54 · `dvc.yaml`, `dvc.lock`, `training/data/sentiment.py`, ADR 0026

## In one sentence

Git versions small pointer files that name the data by its content hash, while the data itself lives
in a cache and a "remote" storage, so every commit says exactly which bytes a model was trained on.

## The problem it solves

- Git isn't built for datasets: large files bloat every clone forever, and licences may forbid
  re-publishing them.
- Without versioning, "the model got worse" can't be traced. Did the code change, or the data?
- Re-running a pipeline by hand means remembering which steps are stale.

## How it works

**Content addressing.** DVC hashes each file (MD5). The hash *is* the name in its cache
(`.dvc/cache/files/md5/97/c5b4…`). Same content, same name: nothing is stored twice.

**Pipelines.** `dvc.yaml` declares stages: a command, its dependencies and its outputs.
`dvc repro` runs a stage only if a dependency's hash changed, then records every hash in `dvc.lock`,
which is committed to git:

```yaml
prepare_sentiment:
  cmd: python -m training.data.sentiment prepare --raw data/raw/sentiment --out data/prepared/sentiment
  deps: [data/raw/sentiment, training/data/sentiment.py]
  outs: [data/prepared/sentiment]
```

**Remotes.** `dvc push` copies cached files to a remote (a folder, S3, …), and `dvc pull` fetches
whatever `dvc.lock` names. A git checkout of an old commit followed by `dvc pull` restores that
commit's data.

```text
git:        dvc.yaml + dvc.lock (hashes)        ← small, reviewed in PRs
cache:      .dvc/cache (by hash)                ← local
remote:     a folder on the data drive          ← dvc push / dvc pull
workspace:  data/raw, data/prepared (ignored)   ← what code reads
```

**Pinning the source** is a separate job: DVC records what you *got*, not whether it's what you
*meant* to get. Lexis also pins the upstream commit and checks a SHA-256 per file.

## How Lexis uses it

- Two stages: `download_sentiment` → `prepare_sentiment`; `uv run dvc repro`.
- The remote is a local folder (`.dvc/config.local`, not committed); analytics off.
- A test checks that git tracks nothing under `data/` but pointer files.
- [Runbook](../runbooks/fetch-and-rebuild-the-data.md) · [Data card](../data/sentiment.md)

## Pitfalls

- **`git add` on a data file:** history keeps it forever, even after deleting it. `.gitignore` plus
  a test prevent it.
- **Forgetting `dvc push`:** the commit names data that exists only on your disk.
- **A stage that doesn't list its code as a dependency:** change the script, and DVC says
  "up to date".
- **Trusting "latest":** an upstream dataset can change under the same name. Pin a revision and
  check hashes.

## Interview check

- *Why not Git LFS?* LFS stores files but has no pipelines or "what's stale" logic, and every
  checkout downloads the pinned large files.
- *What exactly reproduces a training run?* The git commit (code, config, `dvc.lock`) plus
  `dvc pull`.

## Further reading

- DVC, "Get started: data pipelines": https://dvc.org/doc/start/data-pipelines/data-pipelines
