# Runbook: fetch and rebuild the training data

## When to use this

- First time on a machine, or `data/` is empty.
- After changing `training/data/sentiment.py` or `dvc.yaml`.
- `dvc status` reports changes, or you want to check the data is intact.

## Before you start

- The data group: `uv sync --group training --group torch-cuda --group data`. Plain `uv sync`
  removes it, along with the training stack.
- The data drive mounted (`findmnt /dev/sda1`); the DVC remote lives there.

## Steps

1. **Set the local remote** (once per clone; `.dvc/config.local` isn't committed):

   ```bash
   mkdir -p /run/media/lobosanplay/CAFEC3EEFEC3D13D/dvc-remote/lexis
   uv run dvc remote add --local -d local /run/media/lobosanplay/CAFEC3EEFEC3D13D/dvc-remote/lexis
   ```

2. **Get the data.** Pull it from the remote if it was pushed before:

   ```bash
   uv run dvc pull
   ```

   Or build it from the source (downloads about 760 KB from Hugging Face, takes seconds):

   ```bash
   uv run dvc repro
   ```

3. **After `dvc repro` changed anything,** commit `dvc.lock` and push the data:

   ```bash
   uv run dvc push
   git add dvc.lock && git commit -m "build(data): ..."
   ```

## Verify

```bash
uv run dvc status                    # "Data and pipelines are up to date."
cat data/prepared/sentiment/stats.json
```

Every split shows 613 / 108 / 290 per label and language (the [data card](../data/sentiment.md)).

## Roll back

`git checkout <commit> -- dvc.lock dvc.yaml && uv run dvc checkout` restores that commit's data from
the cache (or `dvc pull` if it isn't cached).

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `data error: english/train.jsonl: sha256 …, expected …` | The upstream file differs from the pinned bytes | Don't edit the checksum to pass. Check the revision in `sentiment.py`; a new dataset version is a new ADR |
| `data error: …: N rows, expected M` | A truncated or changed file | `rm -rf data/raw/sentiment && uv run dvc repro` |
| `data error: leakage: …` | A text in two splits | The source changed: stop and investigate |
| `dvc: command not found` / `No module named dvc` | Data group not installed | See "Before you start" |
| `ERROR: failed to pull data from the cloud` | Remote not set, or the drive isn't mounted | Step 1; `udisksctl mount -b /dev/sda1` |
| `dvc status` shows the stages changed on a fresh ext4 clone | `isexec` recorded on NTFS (ADR 0026) | `uv run dvc repro` once and commit `dvc.lock` |

## Related

- [ADR 0026](../adr/0026-sentiment-dataset.md) · [Concept: data versioning with DVC](../concepts/data-versioning-with-dvc.md)
