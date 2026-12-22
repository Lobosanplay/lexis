"""A pretrained encoder fine-tuned for classification, with a plain PyTorch loop.

Not the Hugging Face `Trainer`: a short explicit loop shows every step (and every source of
randomness), and has nothing to configure that could change between library versions:

    for each epoch: shuffle (seeded generator) -> batches -> forward -> loss -> backward
                    -> clip gradients -> AdamW step -> linear warmup/decay schedule step

Saved with `save_pretrained`: safetensors weights (no pickle) plus the tokenizer files.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from statistics import fmean
from typing import Self, cast

import torch
from torch.utils.data import DataLoader, TensorDataset
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    PreTrainedModel,
    PreTrainedTokenizerBase,
)

from training.config import TransformerConfig
from training.data.sentiment import LABELS
from training.dataset import Example
from training.reproducibility import data_generator


def shuffled_batches(
    dataset: TensorDataset, *, batch_size: int, seed: int
) -> DataLoader[tuple[torch.Tensor, ...]]:
    """Batches in a new order every epoch, the same sequence of orders for the same seed."""
    return DataLoader(dataset, batch_size=batch_size, shuffle=True, generator=data_generator(seed))


def _linear_warmup_then_decay(warmup: int, total: int) -> Callable[[int], float]:
    """Learning-rate multiplier per step: 0 -> 1 over `warmup` steps, then 1 -> 0 at `total`.

    Starting gently keeps the first large gradients from wrecking the pretrained weights."""

    def factor(step: int) -> float:
        if step < warmup:
            return step / warmup
        return max(0.0, (total - step) / max(1, total - warmup))

    return factor


class Transformer:
    def __init__(
        self,
        model: PreTrainedModel,
        tokenizer: PreTrainedTokenizerBase,
        config: TransformerConfig,
        device: torch.device,
    ) -> None:
        self.model = model
        self.tokenizer = tokenizer
        self.config = config
        self.device = device
        self.history: list[float] = []

    @classmethod
    def _from(
        cls, source: str, revision: str | None, config: TransformerConfig, device: torch.device
    ) -> Self:
        # The Auto* factories are untyped (they pick the class at run time): cast to the bases.
        tokenizer = cast(
            "PreTrainedTokenizerBase", AutoTokenizer.from_pretrained(source, revision=revision)
        )
        model = cast(
            "PreTrainedModel",
            AutoModelForSequenceClassification.from_pretrained(
                source,
                revision=revision,
                num_labels=len(LABELS),
                id2label=dict(enumerate(LABELS)),
                label2id={name: i for i, name in enumerate(LABELS)},
            ),
        )
        # transformers wraps `to` in a decorator pyright can't read; torch's own method is typed.
        torch.nn.Module.to(model, device)
        return cls(model, tokenizer, config, device)

    def _encode(self, texts: Sequence[str]) -> dict[str, torch.Tensor]:
        encoded = self.tokenizer(
            list(texts),
            truncation=True,
            max_length=self.config.max_length,
            padding=True,
            return_tensors="pt",
        )
        return {"input_ids": encoded["input_ids"], "attention_mask": encoded["attention_mask"]}

    @classmethod
    def train(
        cls,
        config: TransformerConfig,
        examples: Sequence[Example],
        *,
        seed: int,
        device: torch.device,
    ) -> Self:
        # Seeded here, not only by the caller: loading a pretrained encoder creates the
        # classification head with random weights, and dropout draws from the same generator.
        torch.manual_seed(seed)
        self = cls._from(config.pretrained, config.revision, config, device)
        encoded = self._encode([e.text for e in examples])
        labels = torch.tensor([e.label for e in examples])
        loader = shuffled_batches(
            TensorDataset(encoded["input_ids"], encoded["attention_mask"], labels),
            batch_size=config.batch_size,
            seed=seed,
        )
        optimizer = torch.optim.AdamW(
            self.model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
        )
        scheduler = torch.optim.lr_scheduler.LambdaLR(
            optimizer,
            _linear_warmup_then_decay(
                int(config.warmup_ratio * len(loader) * config.epochs), config.epochs * len(loader)
            ),
        )
        for _epoch in range(config.epochs):
            self.model.train()
            losses: list[float] = []
            for input_ids, attention_mask, batch_labels in loader:
                output = self.model(
                    input_ids=input_ids.to(device),
                    attention_mask=attention_mask.to(device),
                    labels=batch_labels.to(device),
                )
                output.loss.backward()
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), config.max_grad_norm)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad()
                losses.append(float(output.loss.item()))
            self.history.append(fmean(losses))
        self.model.eval()
        return self

    def logits(self, texts: Sequence[str]) -> torch.Tensor:
        """Raw scores, shape (len(texts), 3), on the CPU."""
        self.model.eval()
        chunks: list[torch.Tensor] = []
        with torch.no_grad():
            for start in range(0, len(texts), self.config.batch_size):
                batch = self._encode(texts[start : start + self.config.batch_size])
                output = self.model(**{k: v.to(self.device) for k, v in batch.items()})
                chunks.append(output.logits.float().cpu())
        return torch.cat(chunks) if chunks else torch.empty(0, len(LABELS))

    def predict(self, texts: Sequence[str]) -> list[int]:
        return cast("list[int]", self.logits(texts).argmax(dim=1).tolist())

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True)
        self.model.save_pretrained(directory)
        self.tokenizer.save_pretrained(directory)

    @classmethod
    def load(cls, config: TransformerConfig, directory: Path, device: torch.device) -> Self:
        return cls._from(str(directory), None, config, device)
