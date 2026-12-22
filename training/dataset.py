"""Read a prepared split: `{"text", "label", "lang"}` per line (training/data, ADR 0026)."""

import json
from dataclasses import dataclass
from pathlib import Path

from training.data.sentiment import SPLITS


@dataclass(frozen=True)
class Example:
    text: str
    label: int
    lang: str


def load_split(root: Path, split: str) -> list[Example]:
    """The examples of `root/<split>.jsonl`, in file order (shuffling is the trainer's job)."""
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; expected one of {', '.join(SPLITS)}")
    lines = (root / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    return [Example(text=r["text"], label=int(r["label"]), lang=r["lang"]) for r in rows]
