"""Metrics computed by the evaluation executor, never substituted by the UI."""

import numpy as np


def classification_metrics(truth, predicted, classes):
    if len(classes) < 2 or len(set(classes)) != len(classes) or "rest" not in classes:
        raise ValueError("Evaluation needs a fixed unique vocabulary including rest")
    if not len(truth) or len(truth) != len(predicted):
        raise ValueError(
            "Evaluation needs matching nonempty actual and predicted labels"
        )
    positions = {code: index for index, code in enumerate(classes)}
    if any(code not in positions for code in [*truth, *predicted]):
        raise ValueError("Evaluation labels do not match the model vocabulary")
    confusion = np.zeros((len(classes), len(classes)), dtype=np.int64)
    for actual, prediction in zip(truth, predicted):
        confusion[positions[actual], positions[prediction]] += 1
    support, predicted_n = confusion.sum(axis=1), confusion.sum(axis=0)
    diagonal = confusion.diagonal()
    precision = np.divide(
        diagonal, predicted_n, out=np.zeros(len(classes)), where=predicted_n > 0
    )
    recall = np.divide(diagonal, support, out=np.zeros(len(classes)), where=support > 0)
    f1 = np.divide(
        2 * diagonal,
        support + predicted_n,
        out=np.zeros(len(classes)),
        where=(support + predicted_n) > 0,
    )
    rest = positions["rest"]
    return {
        "accuracy": float(diagonal.sum() / confusion.sum()),
        "balanced_accuracy": float(recall[support > 0].mean()),
        "macro_f1": float(f1.mean()),
        "rest_false_activation_rate": (
            float(1 - recall[rest]) if support[rest] else None
        ),
        "rest_missing_reason": (
            None if support[rest] else "No rest windows in the frozen test"
        ),
        "class_order": list(classes),
        "confusion_matrix": confusion.tolist(),
        "test_windows": int(confusion.sum()),
        "per_class": [
            {
                "class_code": code,
                "precision": float(precision[index]),
                "recall": float(recall[index]),
                "f1": float(f1[index]),
                "support": int(support[index]),
            }
            for index, code in enumerate(classes)
        ],
    }
