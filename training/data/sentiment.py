"""English and Spanish sentiment data: download, check and prepare (issue #54, ADR 0026).

Source: Cardiff NLP's `tweet_sentiment_multilingual` (Barbieri et al., 2022), CC BY 3.0 and
Twitter's terms; data card: docs/data/sentiment.md. Run through DVC (`dvc repro`), which calls:

    python -m training.data.sentiment download --out data/raw/sentiment
    python -m training.data.sentiment prepare --raw data/raw/sentiment --out data/prepared/sentiment

`download` fetches the files of one pinned commit and verifies their SHA-256. `prepare` checks
every row (no empty texts, known labels, no duplicates, no leakage between splits, the card's
sizes) and writes one JSONL file per split, `{"text", "label", "lang"}`, plus `stats.json`.
The published splits are kept as they are: comparable with the paper, and the test set is never
reshuffled into training. Texts are never printed or logged.
"""

import argparse
import hashlib
import json
import sys
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path

REPOSITORY = "cardiffnlp/tweet_sentiment_multilingual"
REVISION = "14b13edfbc4046892f6011d114c29c0f83170589"  # 2022-11-30, the dataset's last change

LANGUAGES = {"en": "english", "es": "spanish"}  # ISO 639-1 code -> folder in the source
SPLITS = ("train", "validation", "test")
LABELS = ("negative", "neutral", "positive")  # index = label id, as on the dataset card
EXPECTED_SIZES = {"train": 1839, "validation": 324, "test": 870}  # per language

# sha256 of each source file at REVISION. A mismatch means the bytes aren't the ones we pinned.
CHECKSUMS = {
    "english/train.jsonl": "96596c722cb8074ca0c8df1243a248fe265c49c1aa50ba79c14b24dd23303111",
    "english/validation.jsonl": "dbb766902afc20d3d8cb7655a9c293484ec7ff9244811e4a4598b97f8a2522b7",
    "english/test.jsonl": "cc0aecebfa381614cc14dfe13684f94558e4a28446a52c3acc2eb674694f7785",
    "spanish/train.jsonl": "46495c835f5ca2e23f58f602283d8bed0a380d1c247a5a033fe5b8647de82a27",
    "spanish/validation.jsonl": "4fdfe3a351205acd41f5ed227977ec55f84a175d1d508f29efa72cdb04660b52",
    "spanish/test.jsonl": "6cd7b62449ee93aa27c4bc9c8c4bbede4a6ce59e371e1b8abe7792cb1c8f5293",
}

Fetch = Callable[[str], bytes]
"""Return the bytes of a source file, by its name (`english/train.jsonl`)."""

Row = dict[str, str | int]
Stats = dict[str, dict[str, dict[str, int]]]  # split -> lang -> {"total", <label>: count}


class DataError(Exception):
    """The data isn't what it should be. The message says which file and row."""


def source_url(name: str) -> str:
    return f"https://huggingface.co/datasets/{REPOSITORY}/resolve/{REVISION}/data/{name}"


def fetch_from_hub(name: str) -> bytes:
    # S310 warns about file:// or custom schemes; source_url always builds an https:// URL.
    with urllib.request.urlopen(source_url(name), timeout=60) as response:  # noqa: S310
        body: bytes = response.read()
    return body


def download(
    out: Path, *, fetch: Fetch | None = None, checksums: Mapping[str, str] | None = None
) -> None:
    """Fetch every source file into `out`, verifying each one before it's written."""
    fetch = fetch or fetch_from_hub
    for name, expected in (checksums or CHECKSUMS).items():
        body = fetch(name)
        actual = hashlib.sha256(body).hexdigest()
        if actual != expected:
            raise DataError(f"{name}: sha256 {actual}, expected {expected}")
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial")
        partial.write_bytes(body)
        partial.replace(target)  # atomic: a reader never sees a half-written file


def _read_split(raw: Path, lang: str, split: str, expected_size: int) -> list[Row]:
    name = f"{LANGUAGES[lang]}/{split}.jsonl"
    path = raw / name
    if not path.exists():
        raise DataError(f"{name}: missing (run the download step first)")
    rows: list[Row] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        where = f"{name}:{number}"
        record: dict[str, object] = json.loads(line)
        for field in ("text", "label"):
            if field not in record:
                raise DataError(f"{where}: missing {field!r}")
        text = str(record["text"]).strip()
        label = str(record["label"])  # strings in the source files, ints on the card
        if not text:
            raise DataError(f"{where}: empty text")
        if label not in {str(i) for i in range(len(LABELS))}:
            raise DataError(f"{where}: unknown label {label!r}")
        if text in seen:
            raise DataError(f"{where}: duplicate text")
        seen.add(text)
        rows.append({"text": text, "label": int(label), "lang": lang})
    if len(rows) != expected_size:
        raise DataError(f"{name}: {len(rows)} rows, expected {expected_size}")
    return rows


def _check_leakage(splits: Mapping[str, list[Row]], lang: str) -> None:
    texts = {
        split: {r["text"] for r in rows if r["lang"] == lang} for split, rows in splits.items()
    }
    for first, second in (("train", "validation"), ("train", "test"), ("validation", "test")):
        shared = texts[first] & texts[second]
        if shared:
            raise DataError(f"leakage: {len(shared)} {lang} text in both {first} and {second}")


def _stats(splits: Mapping[str, list[Row]]) -> Stats:
    stats: Stats = {}
    for split, rows in splits.items():
        stats[split] = {}
        for lang in LANGUAGES:
            labels = [r["label"] for r in rows if r["lang"] == lang]
            counts = {name: labels.count(i) for i, name in enumerate(LABELS)}
            stats[split][lang] = {"total": len(labels), **counts}
    return stats


def prepare(raw: Path, out: Path, *, expected_sizes: Mapping[str, int] | None = None) -> Stats:
    """Check the raw files and write `out/{train,validation,test}.jsonl` and `out/stats.json`."""
    sizes = expected_sizes or EXPECTED_SIZES
    splits = {
        split: [row for lang in LANGUAGES for row in _read_split(raw, lang, split, sizes[split])]
        for split in SPLITS
    }
    for lang in LANGUAGES:
        _check_leakage(splits, lang)

    out.mkdir(parents=True, exist_ok=True)
    for split, rows in splits.items():
        lines = (json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
        (out / f"{split}.jsonl").write_text("".join(lines), encoding="utf-8")
    stats = _stats(splits)
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m training.data.sentiment", description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    step_download = steps.add_parser("download", help="fetch and verify the pinned source files")
    step_download.add_argument("--out", type=Path, required=True)
    step_prepare = steps.add_parser("prepare", help="check the data and write the splits")
    step_prepare.add_argument("--raw", type=Path, required=True)
    step_prepare.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.step == "download":
            download(args.out, fetch=fetch_from_hub, checksums=CHECKSUMS)
        else:
            stats = prepare(args.raw, args.out, expected_sizes=EXPECTED_SIZES)
            print(json.dumps(stats))
    except DataError as error:
        print(f"data error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
