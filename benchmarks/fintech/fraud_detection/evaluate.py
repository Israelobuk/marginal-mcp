"""Quality metrics and threshold selection for the fraud-scoring demonstration."""

from __future__ import annotations

import numpy as np
from sklearn import metrics  # type: ignore[import-untyped]

OPERATIONAL_PRECISION = 0.80


def choose_threshold(
    labels: list[int],
    probabilities: np.ndarray,
    min_precision: float = OPERATIONAL_PRECISION,
) -> tuple[float, dict[str, float]]:
    """On optimization data, maximize recall among thresholds meeting precision."""
    y = np.asarray(labels, dtype=np.int8)
    precisions, recalls, thresholds = metrics.precision_recall_curve(y, probabilities)
    eligible = np.flatnonzero(precisions[:-1] >= min_precision)
    if eligible.size == 0:
        # Explicit fallback: use the threshold with highest precision, breaking
        # ties toward recall. The caller records that the target was not met.
        best_precision = int(np.argmax(precisions[:-1]))
        return float(thresholds[best_precision]), {
            "precision": float(precisions[best_precision]),
            "recall": float(recalls[best_precision]),
            "target_met": 0.0,
        }
    best_recall = float(np.max(recalls[eligible]))
    best = int(eligible[np.flatnonzero(recalls[eligible] == best_recall)[0]])
    return float(thresholds[best]), {
        "precision": float(precisions[best]),
        "recall": float(recalls[best]),
        "target_met": 1.0,
    }


def quality_metrics(
    labels: list[int], probabilities: np.ndarray, threshold: float
) -> dict[str, float]:
    y = np.asarray(labels, dtype=np.int8)
    predictions = probabilities >= threshold
    return {
        "average_precision": float(metrics.average_precision_score(y, probabilities)),
        "roc_auc": float(metrics.roc_auc_score(y, probabilities)),
        "precision_at_threshold": float(
            metrics.precision_score(y, predictions, zero_division=0)
        ),
        "recall_at_threshold": float(
            metrics.recall_score(y, predictions, zero_division=0)
        ),
        "threshold": float(threshold),
    }


def bootstrap_average_precision_interval(
    labels: list[int],
    probabilities: np.ndarray,
    seed: int,
    replicates: int = 500,
    block_size: int = 100,
) -> dict[str, float]:
    """Percentile interval over contiguous time blocks, not independent rows."""
    rng = np.random.default_rng(seed)
    y = np.asarray(labels, dtype=np.int8)
    estimates: list[float] = []
    blocks = [
        np.arange(start, min(start + block_size, len(y)))
        for start in range(0, len(y), block_size)
    ]
    for _ in range(replicates):
        selected = rng.integers(0, len(blocks), size=len(blocks))
        indices = np.concatenate([blocks[index] for index in selected])
        indices = indices[: len(y)]
        sample_labels = y[indices]
        if len(np.unique(sample_labels)) != 2:
            continue
        estimates.append(
            float(
                metrics.average_precision_score(sample_labels, probabilities[indices])
            )
        )
    if not estimates:
        return {"lower": float("nan"), "upper": float("nan"), "replicates": 0}
    lower, upper = np.quantile(estimates, [0.025, 0.975])
    return {
        "lower": float(lower),
        "upper": float(upper),
        "replicates": len(estimates),
    }
