"""Training tests need the training group (torch etc.); without it they're not collected.

The default suite, pre-push and the `test` CI job run without it. The `training` CI job installs
it with CPU torch (ADR 0025).
"""

import importlib.util
import json
import random
from pathlib import Path

import pytest

collect_ignore_glob = [] if importlib.util.find_spec("torch") else ["test_*.py"]


# --- shared fixtures (issue #56) ---------------------------------------------------------------
# Libraries are imported inside the fixtures: this file is also loaded where torch isn't installed.

# Words that carry each label (negative, neutral, positive), per language, plus shared filler.
_WORDS = {
    "en": (
        ["bad", "awful", "hate", "sad"],
        ["table", "today", "news", "report"],
        ["good", "great", "love", "happy"],
    ),
    "es": (
        ["malo", "horrible", "odio", "triste"],
        ["mesa", "hoy", "noticia", "informe"],
        ["bueno", "genial", "amor", "feliz"],
    ),
}
_FILLER = ["the", "a", "el", "la", "@user", "#tag"]
TINY_SIZES = {"train": 24, "validation": 9, "test": 9}  # per language, a third per label


def _tiny_rows(split: str, rng: random.Random) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for lang, by_label in _WORDS.items():
        for i in range(TINY_SIZES[split]):
            label = i % 3
            words = rng.sample(by_label[label], 2) + rng.sample(_FILLER, 2)
            rng.shuffle(words)
            rows.append({"text": " ".join([*words, f"{split}{i}"]), "label": label, "lang": lang})
    return rows


@pytest.fixture(scope="session")
def tiny_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A prepared-format folder (`train/validation/test.jsonl`) with 42 texts per language."""
    root = tmp_path_factory.mktemp("tiny-data")
    rng = random.Random(0)
    for split in TINY_SIZES:
        lines = (json.dumps(row) + "\n" for row in _tiny_rows(split, rng))
        (root / f"{split}.jsonl").write_text("".join(lines), encoding="utf-8")
    return root


@pytest.fixture(scope="session")
def tiny_pretrained(tmp_path_factory: pytest.TempPathFactory, tiny_data: Path) -> Path:
    """A 2-layer XLM-R-shaped model with random weights and a word-level tokenizer, saved the way
    a downloaded model is. No network: CI and every test build the same one."""
    import torch
    from tokenizers import Tokenizer, models, pre_tokenizers, processors
    from transformers import (
        PreTrainedTokenizerFast,
        XLMRobertaConfig,
        XLMRobertaForSequenceClassification,
    )

    specials = ["<s>", "<pad>", "</s>", "<unk>", "<mask>"]
    words = sorted(
        {
            w
            for split in TINY_SIZES
            for line in (tiny_data / f"{split}.jsonl").read_text().splitlines()
            for w in json.loads(line)["text"].split()
        }
    )
    vocab = {token: i for i, token in enumerate([*specials, *words])}
    core = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
    core.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    core.post_processor = processors.TemplateProcessing(
        single="<s> $A </s>", special_tokens=[("<s>", vocab["<s>"]), ("</s>", vocab["</s>"])]
    )
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=core,
        bos_token="<s>",
        eos_token="</s>",
        pad_token="<pad>",
        unk_token="<unk>",
        mask_token="<mask>",
        model_max_length=32,
    )
    config = XLMRobertaConfig(
        vocab_size=len(vocab),
        hidden_size=32,
        num_hidden_layers=2,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=40,
        pad_token_id=vocab["<pad>"],
        bos_token_id=vocab["<s>"],
        eos_token_id=vocab["</s>"],
    )
    config.num_labels = 3
    torch.manual_seed(0)
    model = XLMRobertaForSequenceClassification(config)
    directory = tmp_path_factory.mktemp("tiny-pretrained")
    model.save_pretrained(directory)
    tokenizer.save_pretrained(directory)
    return directory
