"""Evaluation: macro-F1, per-class precision/recall, confusion matrix, per language and overall.

Expected values are worked out by hand below, so a wrong metric call can't pass (#56, ADR 0028).
"""

import random
from typing import Any, cast

import pytest
from training.evaluate import evaluate, metrics_for_mlflow

# index:   0    1    2    3    4    5
TRUE = [0, 0, 1, 1, 2, 2]
PRED = [0, 1, 1, 1, 2, 0]
LANGS = ["en", "en", "en", "es", "es", "es"]


def test_overall_metrics_match_the_hand_calculation() -> None:
    overall = evaluate(TRUE, PRED, LANGS)["overall"]

    # negative: predicted at 0 and 5, right at 0 -> P 1/2; true at 0 and 1 -> R 1/2; F1 1/2
    # neutral:  predicted at 1, 2, 3, right at 2, 3 -> P 2/3; true at 2, 3 -> R 1; F1 4/5
    # positive: predicted at 4, right -> P 1; true at 4, 5 -> R 1/2; F1 2/3
    assert overall["n"] == 6
    assert overall["accuracy"] == pytest.approx(4 / 6)
    assert overall["per_class"]["negative"] == pytest.approx(
        {"precision": 1 / 2, "recall": 1 / 2, "f1": 1 / 2, "support": 2}
    )
    assert overall["per_class"]["neutral"] == pytest.approx(
        {"precision": 2 / 3, "recall": 1.0, "f1": 4 / 5, "support": 2}
    )
    assert overall["per_class"]["positive"] == pytest.approx(
        {"precision": 1.0, "recall": 1 / 2, "f1": 2 / 3, "support": 2}
    )
    assert overall["macro_f1"] == pytest.approx((1 / 2 + 4 / 5 + 2 / 3) / 3)
    # rows: true label, columns: predicted label
    assert overall["confusion"] == [[1, 1, 0], [0, 2, 0], [1, 0, 1]]


def test_each_language_is_scored_on_its_own_texts() -> None:
    report = evaluate(TRUE, PRED, LANGS)

    assert set(report) == {"overall", "en", "es"}
    assert report["en"]["n"] == report["es"]["n"] == 3
    assert report["en"]["confusion"] == [[1, 1, 0], [0, 1, 0], [0, 0, 0]]
    assert report["es"]["confusion"] == [[0, 0, 0], [0, 1, 0], [1, 0, 1]]
    assert report["es"]["accuracy"] == pytest.approx(2 / 3)


def test_mlflow_metrics_are_named_split_scope_metric() -> None:
    metrics = metrics_for_mlflow(evaluate(TRUE, PRED, LANGS), "validation")

    assert metrics["validation.overall.macro_f1"] == pytest.approx((1 / 2 + 4 / 5 + 2 / 3) / 3)
    assert metrics["validation.es.accuracy"] == pytest.approx(2 / 3)
    assert metrics["validation.en.negative.recall"] == pytest.approx(1 / 2)
    # 3 scopes x (accuracy, macro_f1 + 3 labels x precision/recall/f1)
    assert len(metrics) == 3 * (2 + 3 * 3)
    assert all(isinstance(value, float) for value in metrics.values())


def test_lengths_must_match() -> None:
    with pytest.raises(ValueError, match="same length"):
        evaluate(TRUE, PRED[:-1], LANGS)


def test_the_metrics_agree_with_scikit_learn_on_random_predictions() -> None:
    # The hand-written metrics against the reference implementation, on 500 random labels.
    # scikit-learn has no type stubs, and pyright misreads its signatures (`average` as str), so
    # the reference is used untyped, here only.
    from sklearn import metrics

    sk = cast("Any", metrics)

    rng = random.Random(0)
    true = [rng.randrange(3) for _ in range(500)]
    pred = [rng.randrange(3) for _ in range(500)]
    overall = evaluate(true, pred, ["en"] * 500)["overall"]

    precision, recall, f1, _ = sk.precision_recall_fscore_support(
        true, pred, labels=[0, 1, 2], average=None, zero_division=0
    )
    for i, name in enumerate(("negative", "neutral", "positive")):
        assert overall["per_class"][name]["precision"] == pytest.approx(precision[i])
        assert overall["per_class"][name]["recall"] == pytest.approx(recall[i])
        assert overall["per_class"][name]["f1"] == pytest.approx(f1[i])
    assert overall["macro_f1"] == pytest.approx(sk.f1_score(true, pred, average="macro"))
    assert overall["accuracy"] == pytest.approx(sk.accuracy_score(true, pred))
    assert overall["confusion"] == sk.confusion_matrix(true, pred, labels=[0, 1, 2]).tolist()


def test_a_class_never_predicted_scores_zero_not_an_error() -> None:
    overall = evaluate([0, 1, 2], [0, 0, 0], ["en"] * 3)["overall"]

    assert overall["per_class"]["positive"] == {
        "precision": 0.0,
        "recall": 0.0,
        "f1": 0.0,
        "support": 1,
    }
