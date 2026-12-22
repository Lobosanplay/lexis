"""The run config: one TOML file per training run, validated before anything starts (ADR 0028).

    task = "sentiment"
    seed = 13                    # required: no silent default seed
    device = "auto"              # auto | cpu | cuda

    [data]
    path = "data/prepared/sentiment"

    [model]
    kind = "tfidf-lr"            # or "transformer"; each kind allows its own keys
    c = 1.0

Unknown keys are errors (`extra="forbid"`): a misspelt `learning_rte` would otherwise be ignored
and the run would quietly use the default. The evaluation split isn't here on purpose: it's a
command-line choice (`--split test`), so no config file can make the test set the default.
"""

import re
import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from training.tracking import SLUG_MAX, SLUG_PATTERN

Slug = Annotated[str, Field(pattern=SLUG_PATTERN, max_length=SLUG_MAX)]
_COMMIT = re.compile(r"[0-9a-f]{40}")


class ConfigError(Exception):
    """The config file can't be used. The message names the file and the field."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DataConfig(_Strict):
    path: str = "data/prepared/sentiment"  # a DVC output (dvc.yaml); relative to the repo root


class TfidfLrConfig(_Strict):
    """TF-IDF features + logistic regression (scikit-learn)."""

    kind: Literal["tfidf-lr"]
    name: Slug = "tfidf-lr"  # the model part of the run name
    analyzer: Literal["word", "char_wb"] = "word"
    ngram_min: int = Field(default=1, ge=1, le=8)
    ngram_max: int = Field(default=2, ge=1, le=8)
    min_df: int = Field(default=1, ge=1)
    max_features: int | None = Field(default=None, ge=1)
    sublinear_tf: bool = True
    alpha: float = Field(default=1.0, gt=0)  # regularisation strength (scikit-learn 1.10's 1/C)
    max_iter: int = Field(default=1000, ge=1)

    @model_validator(mode="after")
    def _ngram_range(self) -> Self:
        if self.ngram_max < self.ngram_min:
            raise ValueError("ngram_max must be >= ngram_min")
        return self


class TransformerConfig(_Strict):
    """A pretrained encoder fine-tuned for classification (Hugging Face transformers)."""

    kind: Literal["transformer"]
    name: Slug
    pretrained: str  # a Hugging Face model ID, or a local folder saved with save_pretrained
    revision: str | None = None  # the model's commit on the Hub; required for Hub IDs
    max_length: int = Field(default=128, ge=8, le=512)  # tokens; longer texts are truncated
    epochs: int = Field(default=3, ge=1, le=100)
    batch_size: int = Field(default=16, ge=1, le=256)
    learning_rate: float = Field(default=2e-5, gt=0, le=1)
    weight_decay: float = Field(default=0.01, ge=0)
    warmup_ratio: float = Field(default=0.1, ge=0, lt=1)
    max_grad_norm: float = Field(default=1.0, gt=0)

    @model_validator(mode="after")
    def _pinned(self) -> Self:
        if self.revision is None:
            if not Path(self.pretrained).is_dir():
                raise ValueError(
                    f"{self.pretrained!r} is a Hub model: pin a revision (its commit SHA), "
                    "or the weights could change under the same name"
                )
        elif not _COMMIT.fullmatch(self.revision):
            raise ValueError("revision must be a 40-character commit SHA, not a branch or tag")
        return self


ModelConfig = Annotated[TfidfLrConfig | TransformerConfig, Field(discriminator="kind")]


class RunConfig(_Strict):
    task: Slug
    seed: int = Field(ge=0, le=2**32 - 1)  # NumPy's legacy seed range
    device: Literal["auto", "cpu", "cuda"] = "auto"
    data: DataConfig = DataConfig()
    model: ModelConfig


def load_config(path: Path) -> tuple[RunConfig, bytes]:
    """The validated config and the file's exact bytes (copied next to the exported model)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise ConfigError(f"{path}: not found") from None
    try:
        document = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: not valid TOML ({error})") from None
    try:
        return RunConfig.model_validate(document), raw
    except ValidationError as error:
        raise ConfigError(f"{path}: {error}") from None
