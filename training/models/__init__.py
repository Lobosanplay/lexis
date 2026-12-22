"""The model kinds a run config can name (`[model] kind = ...`), behind one interface (ADR 0028)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import torch

from training.config import TfidfLrConfig, TransformerConfig
from training.dataset import Example
from training.models.tfidf_lr import TfidfLr
from training.models.transformer import Transformer


class Classifier(Protocol):
    @property
    def history(self) -> Sequence[float]:
        """Mean training loss per epoch (empty for models trained in one step)."""
        ...

    def predict(self, texts: Sequence[str]) -> list[int]: ...

    def save(self, directory: Path) -> None:
        """Write the model into `directory`, which must not exist yet."""
        ...


def train_model(
    config: TfidfLrConfig | TransformerConfig,
    examples: Sequence[Example],
    *,
    seed: int,
    device: torch.device,
) -> Classifier:
    if isinstance(config, TfidfLrConfig):
        return TfidfLr.train(config, examples, seed=seed)
    return Transformer.train(config, examples, seed=seed, device=device)


def load_model(
    config: TfidfLrConfig | TransformerConfig, directory: Path, device: torch.device
) -> Classifier:
    if isinstance(config, TfidfLrConfig):
        return TfidfLr.load(directory)
    return Transformer.load(config, directory, device)
