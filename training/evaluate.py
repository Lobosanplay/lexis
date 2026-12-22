"""Classification metrics, overall and per language (issue #56, ADR 0028).

The headline number is **macro-F1**: the mean of the per-class F1 scores, so every class counts
the same however many texts it has. Accuracy is reported too, but on skewed real traffic it
rewards always predicting the common class.

Everything is derived from the confusion matrix, in plain Python: few lines, fully typed, and
checked against scikit-learn in the tests. For each class c:

    precision = right c predictions / all c predictions      (column c)
    recall    = right c predictions / all texts labelled c   (row c)
    F1        = 2 * precision * recall / (precision + recall)

A ratio with nothing to divide by (a class never predicted, or absent) counts as 0.
"""

from collections.abc import Sequence
from typing import Any

from training.data.sentiment import LABELS

Report = dict[str, dict[str, Any]]  # scope ("overall", "en", "es") -> metrics


def _ratio(numerator: int | float, denominator: int | float) -> float:
    return numerator / denominator if denominator else 0.0


def confusion(true: Sequence[int], pred: Sequence[int]) -> list[list[int]]:
    """rows: true label, columns: predicted label, both in LABELS order."""
    matrix = [[0] * len(LABELS) for _ in LABELS]
    for t, p in zip(true, pred, strict=True):
        matrix[t][p] += 1
    return matrix


def _scope(true: Sequence[int], pred: Sequence[int]) -> dict[str, Any]:
    matrix = confusion(true, pred)
    per_class: dict[str, dict[str, float | int]] = {}
    for i, name in enumerate(LABELS):
        right = matrix[i][i]
        support = sum(matrix[i])
        precision = _ratio(right, sum(row[i] for row in matrix))
        recall = _ratio(right, support)
        f1 = _ratio(2 * precision * recall, precision + recall)
        per_class[name] = {"precision": precision, "recall": recall, "f1": f1, "support": support}
    return {
        "n": len(true),
        "accuracy": _ratio(sum(matrix[i][i] for i in range(len(LABELS))), len(true)),
        "macro_f1": sum(float(c["f1"]) for c in per_class.values()) / len(LABELS),
        "per_class": per_class,
        "confusion": matrix,
    }


def evaluate(true: Sequence[int], pred: Sequence[int], langs: Sequence[str]) -> Report:
    if not len(true) == len(pred) == len(langs):
        raise ValueError("true, pred and langs must have the same length")
    report: Report = {"overall": _scope(true, pred)}
    for lang in sorted(set(langs)):
        keep = [i for i, value in enumerate(langs) if value == lang]
        report[lang] = _scope([true[i] for i in keep], [pred[i] for i in keep])
    return report


def metrics_for_mlflow(report: Report, split: str) -> dict[str, float]:
    """`<split>.<scope>.macro_f1`, `<split>.<scope>.<label>.recall`, ... (numbers only)."""
    metrics: dict[str, float] = {}
    for scope, values in report.items():
        prefix = f"{split}.{scope}"
        metrics[f"{prefix}.accuracy"] = float(values["accuracy"])
        metrics[f"{prefix}.macro_f1"] = float(values["macro_f1"])
        for label, scores in values["per_class"].items():
            for name in ("precision", "recall", "f1"):
                metrics[f"{prefix}.{label}.{name}"] = float(scores[name])
    return metrics
