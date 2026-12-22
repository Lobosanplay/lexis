"""Download and prepare the EN/ES sentiment data, on tiny fake files (issue #54, ADR 0026).

No network: `download` takes the fetch function and the checksums, so these tests serve made-up
files. The real files are fetched by `dvc repro` (runbook: fetch and rebuild the data).
"""

import hashlib
import io
import json
import re
from pathlib import Path

import pytest
from training.data import sentiment
from training.data.sentiment import DataError

SIZES = {"train": 3, "validation": 2, "test": 2}


def _rows(lang: str, split: str) -> list[dict[str, str]]:
    n = SIZES[split]
    # Labels as the real files have them: strings.
    return [{"text": f"{lang} {split} tweet {i}", "label": str(i % 3)} for i in range(n)]


def _file(rows: list[dict[str, str]]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()


@pytest.fixture
def raw_files() -> dict[str, bytes]:
    """Fake source files, keyed like the real ones: `english/train.jsonl`."""
    return {
        f"{source}/{split}.jsonl": _file(_rows(lang, split))
        for lang, source in sentiment.LANGUAGES.items()
        for split in sentiment.SPLITS
    }


def _checksums(files: dict[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}


@pytest.fixture
def raw_dir(tmp_path: Path, raw_files: dict[str, bytes]) -> Path:
    directory = tmp_path / "raw"
    sentiment.download(directory, fetch=raw_files.__getitem__, checksums=_checksums(raw_files))
    return directory


def _read(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


# --- the source --------------------------------------------------------------------------


def test_the_source_is_pinned_to_a_commit() -> None:
    # A branch name ("main") could change under us; a commit can't.
    url = sentiment.source_url("english/train.jsonl")

    assert url == (
        "https://huggingface.co/datasets/cardiffnlp/tweet_sentiment_multilingual/resolve/"
        "14b13edfbc4046892f6011d114c29c0f83170589/data/english/train.jsonl"
    )


def test_every_source_file_has_a_checksum() -> None:
    expected = {f"{s}/{split}.jsonl" for s in ("english", "spanish") for split in sentiment.SPLITS}

    assert set(sentiment.CHECKSUMS) == expected
    assert all(len(digest) == 64 for digest in sentiment.CHECKSUMS.values())


def test_label_ids_follow_the_dataset_card() -> None:
    # Card: 0 negative, 1 neutral, 2 positive. A swapped mapping would train a model that is
    # confidently wrong, and every metric would still look fine.
    assert sentiment.LABELS == ("negative", "neutral", "positive")


# --- download ------------------------------------------------------------------------------


def test_download_writes_every_file(raw_dir: Path, raw_files: dict[str, bytes]) -> None:
    for name, body in raw_files.items():
        assert (raw_dir / name).read_bytes() == body


def test_a_file_that_does_not_match_its_checksum_is_rejected(
    tmp_path: Path, raw_files: dict[str, bytes]
) -> None:
    checksums = _checksums(raw_files)
    tampered = {**raw_files, "spanish/test.jsonl": b'{"text": "changed", "label": "0"}\n'}

    with pytest.raises(DataError, match=re.escape("spanish/test.jsonl: sha256")):
        sentiment.download(tmp_path / "raw", fetch=tampered.__getitem__, checksums=checksums)

    # Nothing half-written is left behind for `prepare` to read.
    assert not (tmp_path / "raw" / "spanish" / "test.jsonl").exists()


# --- prepare -------------------------------------------------------------------------------


def test_prepare_writes_one_file_per_split_with_both_languages(
    raw_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "prepared"

    sentiment.prepare(raw_dir, out, expected_sizes=SIZES)

    train = _read(out / "train.jsonl")
    assert len(train) == 2 * SIZES["train"]
    assert train[0] == {"text": "en train tweet 0", "label": 0, "lang": "en"}
    assert {row["lang"] for row in train} == {"en", "es"}
    assert all(isinstance(row["label"], int) for row in train)  # strings in the source
    assert sorted(p.name for p in out.iterdir()) == [
        "stats.json",
        "test.jsonl",
        "train.jsonl",
        "validation.jsonl",
    ]


def test_prepare_reports_size_and_balance_per_language(raw_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "prepared"

    stats = sentiment.prepare(raw_dir, out, expected_sizes=SIZES)

    assert stats["train"]["es"] == {"total": 3, "negative": 1, "neutral": 1, "positive": 1}
    assert stats["validation"]["en"] == {"total": 2, "negative": 1, "neutral": 1, "positive": 0}
    assert json.loads((out / "stats.json").read_text()) == stats


def test_prepare_is_deterministic(raw_dir: Path, tmp_path: Path) -> None:
    sentiment.prepare(raw_dir, tmp_path / "a", expected_sizes=SIZES)
    sentiment.prepare(raw_dir, tmp_path / "b", expected_sizes=SIZES)

    for name in ("train.jsonl", "validation.jsonl", "test.jsonl", "stats.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


# --- data checks ---------------------------------------------------------------------------


def _with(raw_dir: Path, name: str, rows: list[dict[str, str]]) -> Path:
    (raw_dir / name).write_bytes(_file(rows))
    return raw_dir


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([{"text": "   ", "label": "0"}], "empty text"),
        ([{"text": "ok", "label": "3"}], "unknown label '3'"),
        ([{"text": "ok"}], "missing 'label'"),
        ([{"text": "same", "label": "0"}, {"text": "same ", "label": "1"}], "duplicate text"),
    ],
)
def test_bad_rows_are_rejected_with_their_location(
    raw_dir: Path, tmp_path: Path, rows: list[dict[str, str]], message: str
) -> None:
    _with(raw_dir, "english/validation.jsonl", rows)

    with pytest.raises(DataError, match=rf"english/validation.jsonl:\d+: {message}"):
        sentiment.prepare(raw_dir, tmp_path / "out", expected_sizes={**SIZES, "validation": 1})


def test_a_test_text_seen_in_training_is_leakage(raw_dir: Path, tmp_path: Path) -> None:
    leaked = _rows("en", "test")
    leaked[0]["text"] = "en train tweet 1"  # also in english/train.jsonl
    _with(raw_dir, "english/test.jsonl", leaked)

    with pytest.raises(DataError, match="leakage: 1 en text in both train and test"):
        sentiment.prepare(raw_dir, tmp_path / "out", expected_sizes=SIZES)


def test_an_unexpected_split_size_is_rejected(raw_dir: Path, tmp_path: Path) -> None:
    # The source changed, or a file was truncated: stop rather than train on it.
    with pytest.raises(DataError, match=re.escape("english/train.jsonl: 3 rows, expected 4")):
        sentiment.prepare(raw_dir, tmp_path / "out", expected_sizes={**SIZES, "train": 4})


def test_the_real_sizes_are_the_dataset_cards() -> None:
    assert sentiment.EXPECTED_SIZES == {"train": 1839, "validation": 324, "test": 870}


# --- command line ---------------------------------------------------------------------------


def test_the_command_line_runs_both_steps(
    tmp_path: Path, raw_files: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sentiment, "fetch_from_hub", raw_files.__getitem__)
    monkeypatch.setattr(sentiment, "CHECKSUMS", _checksums(raw_files))
    monkeypatch.setattr(sentiment, "EXPECTED_SIZES", SIZES)

    assert sentiment.main(["download", "--out", str(tmp_path / "raw")]) == 0
    assert (
        sentiment.main(
            ["prepare", "--raw", str(tmp_path / "raw"), "--out", str(tmp_path / "prepared")]
        )
        == 0
    )
    assert (tmp_path / "prepared" / "stats.json").exists()


def test_a_data_error_exits_1_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "raw").mkdir()

    assert sentiment.main(["prepare", "--raw", str(tmp_path / "raw"), "--out", str(tmp_path)]) == 1
    assert "english/train.jsonl: missing" in capsys.readouterr().err


def test_the_real_fetch_reads_the_pinned_url(monkeypatch: pytest.MonkeyPatch) -> None:
    requested: list[tuple[str, float]] = []

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        requested.append((url, timeout))
        return io.BytesIO(b"body")

    monkeypatch.setattr(sentiment.urllib.request, "urlopen", urlopen)

    assert sentiment.fetch_from_hub("spanish/test.jsonl") == b"body"
    assert requested == [(sentiment.source_url("spanish/test.jsonl"), 60)]
