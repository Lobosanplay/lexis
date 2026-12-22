"""Both model kinds train reproducibly and survive save/load (issue #56, ADR 0028).

The baseline must reproduce exactly; the transformer's logits within 1e-5 on CPU (the tolerance the
issue asks us to state). Trained on the tiny fixture from conftest.py.
"""

from pathlib import Path
from typing import cast

import pytest
import torch
from torch.utils.data import TensorDataset
from training.config import TfidfLrConfig, TransformerConfig
from training.dataset import Example, load_split
from training.models import load_model
from training.models.tfidf_lr import TfidfLr
from training.models.transformer import Transformer, shuffled_batches
from training.reproducibility import seed_everything

CPU = torch.device("cpu")
TOLERANCE = 1e-5


def _texts(examples: list[Example]) -> list[str]:
    return [e.text for e in examples]


# --- baseline ------------------------------------------------------------------------------------


def test_the_baseline_learns_the_tiny_data(tiny_data: Path) -> None:
    model = TfidfLr.train(TfidfLrConfig(kind="tfidf-lr"), load_split(tiny_data, "train"), seed=1)
    validation = load_split(tiny_data, "validation")

    predictions = model.predict(_texts(validation))

    correct = sum(p == e.label for p, e in zip(predictions, validation, strict=True))
    assert correct / len(validation) >= 0.8  # chance is 1/3


def test_the_baseline_is_exactly_reproducible(tiny_data: Path, tmp_path: Path) -> None:
    train = load_split(tiny_data, "train")
    texts = _texts(load_split(tiny_data, "validation"))
    first = TfidfLr.train(TfidfLrConfig(kind="tfidf-lr"), train, seed=1)
    second = TfidfLr.train(TfidfLrConfig(kind="tfidf-lr"), train, seed=1)

    assert first.predict(texts) == second.predict(texts)
    assert first.probabilities(texts).tolist() == second.probabilities(texts).tolist()
    first.save(tmp_path / "a")
    second.save(tmp_path / "b")
    assert (tmp_path / "a" / "model.joblib").read_bytes() == (
        tmp_path / "b" / "model.joblib"
    ).read_bytes()


def test_the_baseline_round_trips_through_its_folder(tiny_data: Path, tmp_path: Path) -> None:
    config = TfidfLrConfig(kind="tfidf-lr")
    model = TfidfLr.train(config, load_split(tiny_data, "train"), seed=1)
    texts = _texts(load_split(tiny_data, "test"))
    model.save(tmp_path / "model")

    loaded = load_model(config, tmp_path / "model", CPU)

    assert isinstance(loaded, TfidfLr)
    assert loaded.predict(texts) == model.predict(texts)


# --- transformer ---------------------------------------------------------------------------------


@pytest.fixture
def tiny_config(tiny_pretrained: Path) -> TransformerConfig:
    return TransformerConfig(
        kind="transformer",
        name="tiny",
        pretrained=str(tiny_pretrained),
        max_length=16,
        epochs=6,
        batch_size=8,
        learning_rate=1e-3,
        warmup_ratio=0.0,
    )


def test_the_transformer_learns_the_tiny_data(
    tiny_config: TransformerConfig, tiny_data: Path
) -> None:
    model = Transformer.train(tiny_config, load_split(tiny_data, "train"), seed=1, device=CPU)

    assert len(model.history) == tiny_config.epochs
    assert model.history[-1] < model.history[0]  # mean training loss per epoch went down


def test_the_transformer_reproduces_within_the_tolerance(
    tiny_config: TransformerConfig, tiny_data: Path
) -> None:
    train = load_split(tiny_data, "train")
    texts = _texts(load_split(tiny_data, "validation"))

    first = Transformer.train(tiny_config, train, seed=1, device=CPU)
    second = Transformer.train(tiny_config, train, seed=1, device=CPU)

    assert torch.allclose(first.logits(texts), second.logits(texts), atol=TOLERANCE, rtol=0)
    assert first.predict(texts) == second.predict(texts)
    assert first.history == pytest.approx(second.history, abs=TOLERANCE)


def test_another_seed_trains_a_different_transformer(
    tiny_config: TransformerConfig, tiny_data: Path
) -> None:
    train = load_split(tiny_data, "train")
    texts = _texts(load_split(tiny_data, "validation"))

    first = Transformer.train(tiny_config, train, seed=1, device=CPU)
    other = Transformer.train(tiny_config, train, seed=2, device=CPU)

    assert not torch.allclose(first.logits(texts), other.logits(texts), atol=TOLERANCE, rtol=0)


def test_the_transformer_round_trips_through_its_folder(
    tiny_config: TransformerConfig, tiny_data: Path, tmp_path: Path
) -> None:
    model = Transformer.train(tiny_config, load_split(tiny_data, "train"), seed=1, device=CPU)
    texts = _texts(load_split(tiny_data, "test"))
    model.save(tmp_path / "model")

    loaded = load_model(tiny_config, tmp_path / "model", CPU)

    assert sorted(p.name for p in (tmp_path / "model").iterdir()) == [
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
    ]
    assert isinstance(loaded, Transformer)
    assert torch.allclose(loaded.logits(texts), model.logits(texts), atol=TOLERANCE, rtol=0)


def test_texts_longer_than_max_length_are_truncated(
    tiny_config: TransformerConfig, tiny_data: Path
) -> None:
    model = Transformer.train(tiny_config, load_split(tiny_data, "train"), seed=1, device=CPU)

    assert model.predict(["good " * 100]) in ([0], [1], [2])


def test_the_dataset_rejects_an_unknown_split(tiny_data: Path) -> None:
    with pytest.raises(ValueError, match="unknown split 'dev'"):
        load_split(tiny_data, "dev")


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs a CUDA GPU (CI has none)")
def test_the_transformer_reproduces_on_the_gpu_too(
    tiny_config: TransformerConfig, tiny_data: Path
) -> None:
    # Same tolerance as on CPU: seed_everything's deterministic settings make CUDA repeatable.
    seed_everything(1)
    cuda = torch.device("cuda")
    train = load_split(tiny_data, "train")
    texts = _texts(load_split(tiny_data, "validation"))

    first = Transformer.train(tiny_config, train, seed=1, device=cuda)
    second = Transformer.train(tiny_config, train, seed=1, device=cuda)

    assert torch.allclose(first.logits(texts), second.logits(texts), atol=TOLERANCE, rtol=0)


def _orders(seed: int, epochs: int = 2) -> list[list[int]]:
    loader = shuffled_batches(TensorDataset(torch.arange(12)), batch_size=4, seed=seed)
    return [[int(i) for batch in loader for i in batch[0]] for _ in range(epochs)]


def test_the_batch_order_follows_the_seed() -> None:
    first = _orders(1)

    assert _orders(1) == first
    assert _orders(2) != first
    assert first[0] != first[1]  # reshuffled every epoch
    assert sorted(first[0]) == list(range(12))  # every example once per epoch


def test_the_baseline_uses_every_config_key(tiny_data: Path) -> None:
    config = TfidfLrConfig(
        kind="tfidf-lr",
        analyzer="char_wb",
        ngram_min=2,
        ngram_max=3,
        min_df=2,
        max_features=50,
        sublinear_tf=False,
        alpha=0.5,
        max_iter=77,
    )

    model = TfidfLr.train(config, load_split(tiny_data, "train"), seed=5)

    params = cast("dict[str, object]", model.pipeline.get_params())
    assert {
        name: params[name]
        for name in (
            "tfidf__analyzer",
            "tfidf__ngram_range",
            "tfidf__min_df",
            "tfidf__max_features",
            "tfidf__sublinear_tf",
            "lr__alpha",
            "lr__max_iter",
            "lr__random_state",
        )
    } == {
        "tfidf__analyzer": "char_wb",
        "tfidf__ngram_range": (2, 3),
        "tfidf__min_df": 2,
        "tfidf__max_features": 50,
        "tfidf__sublinear_tf": False,
        "lr__alpha": 0.5,
        "lr__max_iter": 77,
        "lr__random_state": 5,
    }
