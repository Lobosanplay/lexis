"""Baseline: TF-IDF features + logistic regression (scikit-learn), trained in one step.

Saved with joblib, which is a pickle: loading one runs code from the file, so only load folders
this project wrote. Only training code loads them; the API will get an ONNX export (#58, ADR 0028).
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Self, cast

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from training.config import TfidfLrConfig
from training.dataset import Example

_FILE = "model.joblib"


class TfidfLr:
    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline
        self.history: list[float] = []

    @classmethod
    def train(cls, config: TfidfLrConfig, examples: Sequence[Example], *, seed: int) -> Self:
        pipeline = Pipeline(
            [
                (
                    "tfidf",
                    TfidfVectorizer(
                        analyzer=config.analyzer,
                        ngram_range=(config.ngram_min, config.ngram_max),
                        min_df=config.min_df,
                        max_features=config.max_features,
                        sublinear_tf=config.sublinear_tf,
                    ),
                ),
                # lbfgs is deterministic; random_state is set anyway, for solvers that aren't.
                (
                    "lr",
                    LogisticRegression(
                        alpha=config.alpha, max_iter=config.max_iter, random_state=seed
                    ),
                ),
            ]
        )
        pipeline.fit([e.text for e in examples], [e.label for e in examples])
        return cls(pipeline)

    def predict(self, texts: Sequence[str]) -> list[int]:
        labels = cast("np.ndarray[Any, np.dtype[np.int64]]", self.pipeline.predict(list(texts)))
        return [int(label) for label in labels]

    def probabilities(self, texts: Sequence[str]) -> np.ndarray:
        return cast("np.ndarray", self.pipeline.predict_proba(list(texts)))

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True)
        joblib.dump(self.pipeline, directory / _FILE)

    @classmethod
    def load(cls, directory: Path) -> Self:
        return cls(joblib.load(directory / _FILE))
