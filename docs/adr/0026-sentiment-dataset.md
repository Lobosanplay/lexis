# 0026: Sentiment data: Cardiff's multilingual tweets, pinned, versioned by DVC with a local remote

- **Status:** accepted
- **Date:** 2026-12-22
- **Issue/PR:** #54

## Context

Lexis is bilingual, so the sentiment model needs English *and* Spanish data, ideally labelled the
same way. The owner's original notebook used an English-only dataset, which can't serve that goal.
The data must have a licence that allows this use, be reproducible byte for byte, and never be
committed to git (AGENTS.md §6).

## Decision

- **Dataset:** Cardiff NLP's `tweet_sentiment_multilingual` (English and Spanish parts): three
  labels, the same scheme in both languages, CC BY 3.0 plus Twitter's terms
  ([data card](../data/sentiment.md)).
- **Pinned:** files are fetched from one Hugging Face commit over plain HTTPS and verified against
  SHA-256 values in the code, before anything is written. The `datasets` library isn't used for
  this: the dataset ships a loading script, which `datasets` 5.x no longer runs.
- **Published splits kept** (train 1 839, validation 324, test 870 per language). Comparable with
  the paper, and the test set never mixes into training.
- **Checked on every run:** empty texts, labels, duplicates, cross-split leakage and the card's
  sizes. `prepare` writes `data/prepared/sentiment/{train,validation,test}.jsonl` with `lang`
  added, plus `stats.json`. The output is deterministic.
- **DVC 3.67.1** in a new `data` dependency group (a CLI only; no code imports it).
  `dvc.yaml` has two stages, `download_sentiment` → `prepare_sentiment`, each depending on the
  script, and `dvc.lock` pins the outputs. Usage analytics are off (`core.analytics false`).
- **Remote:** a local folder on the data drive, set in the gitignored `.dvc/config.local`. Nothing
  is uploaded anywhere. CI has no data: its tests use made-up files, and `tests/unit/test_dvc_pipeline.py`
  checks `dvc.yaml` against the code.

## Alternatives considered

| Option | Why rejected |
| --- | --- |
| SST-2, IMDB (EN) | English only; licences "unknown" / "other" on their cards |
| The notebook's English dataset + a separate Spanish one | Two labelling schemes and domains; the per-language comparison would compare datasets, not languages |
| Amazon Reviews Multi (EN + ES) | Withdrawn by Amazon; non-commercial terms |
| Brand24 MMS | Gated, licence "other" |
| TASS (ES) | Needs a signed agreement |
| Re-splitting with a seed | Breaks comparability with the paper; nothing to gain with balanced splits |
| A cloud DVC remote (S3, GCS, Google Drive) | Credentials and cost, and it would re-publish tweets; revisit in M11 if CI needs real data |
| Downloading in the training command | No cache, no record of what was used; DVC's `dvc.lock` is that record |

## Consequences

- The model sees about 1 800 training examples per language: fine for fine-tuning, weak for the
  baseline. Results only generalise to tweet-like text.
- A clone without access to the data drive rebuilds the data with `dvc repro`, which downloads it
  again. Hugging Face must still serve that commit.
- Some transitive packages of DVC were under 7 days old when locked: asyncssh, diskcache,
  multidict, pygit2, pyparsing, semver, urllib3.
- `dvc.lock` records `isexec: true` for the script: every file on this NTFS drive reports the
  executable bit. On a clone on ext4, `dvc status` may report the stage as changed once.
