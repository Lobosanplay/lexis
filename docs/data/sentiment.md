# Data card: sentiment (EN + ES)

- **Issue:** #54 · **Decision:** [ADR 0026](../adr/0026-sentiment-dataset.md)
- **Code:** `training/data/sentiment.py` · **Pipeline:** `dvc.yaml` (`download_sentiment`, `prepare_sentiment`)
- **Rebuild:** [runbook](../runbooks/fetch-and-rebuild-the-data.md)

## Source

Cardiff NLP, `tweet_sentiment_multilingual`, the multilingual sentiment benchmark introduced with
XLM-T, a Twitter-adapted multilingual language model (Barbieri, Espinosa Anke and
Camacho-Collados, *XLM-T: Multilingual Language Models in Twitter for Sentiment Analysis and Beyond*,
LREC 2022). Lexis uses its English and Spanish parts.

- Hugging Face: `cardiffnlp/tweet_sentiment_multilingual`, pinned to commit
  `14b13edfbc4046892f6011d114c29c0f83170589` (2022-11-30, the dataset's last change).
- Every file's SHA-256 is in `training/data/sentiment.py`; the download fails on any mismatch.

## Licence

**CC BY 3.0** (as stated on the dataset card), plus Twitter's Terms of Service and Developer
Agreement. In practice:

- Attribute the dataset and cite the paper wherever results are published (the model card, #60).
- Don't re-publish the tweets. Lexis's DVC remote is a local folder; nothing is uploaded.
- Commercial use: CC BY allows it, but Twitter's terms add their own conditions. Lexis is a
  portfolio project, so this is noted, not resolved.

## Contents

Three labels: `0` negative, `1` neutral, `2` positive (the card's mapping; checked by a test). The
source files store labels as strings (`"0"`); `prepare` writes integers.

Per language, from `data/prepared/sentiment/stats.json`:

| Split | Total | Negative | Neutral | Positive |
| --- | --- | --- | --- | --- |
| train | 1 839 | 613 | 613 | 613 |
| validation | 324 | 108 | 108 | 108 |
| test | 870 | 290 | 290 | 290 |

The numbers are identical for English and Spanish: 6 066 texts in all. The published splits are
kept as they are.

Prepared format, one JSON object per line: `{"label": 0, "lang": "es", "text": "..."}`.

## Checks (run by every `prepare`)

No empty texts, only known labels, no duplicate texts in a file, no text in two splits of the same
language (leakage), and each file's row count equal to the card's. On the real data all of these
hold, and no text appears in both languages.

## Known limits and biases

- **Small:** about 1 800 training examples per language. Enough to fine-tune a pretrained
  multilingual model; limiting for a bag-of-words baseline.
- **Tweets only.** The card doesn't say when they were collected; its licence link points to the
  SemEval tweet task's group, so expect older Twitter. Short, informal, with `@user` placeholders,
  hashtags and emoji. Expect weaker results on reviews, news or formal text.
- **Artificially balanced:** real traffic is rarely a third of each class, so accuracy on this test
  set overstates accuracy on skewed real data. Report macro-F1 and per-class metrics (#56).
- **Spanish variety** isn't documented (Spain vs Latin America). Treat dialect coverage as unknown.
- Labels come from annotators of the original collections. Sarcasm and irony are common error
  sources (M5 has its own irony model).
