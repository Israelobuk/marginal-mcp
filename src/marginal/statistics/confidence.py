"""Deterministic bootstrap intervals, including paired and block resampling."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, slots=True)
class ConfidenceInterval:
    estimate: float
    lower: float
    upper: float
    confidence_level: float
    method: str
    resamples: int
    warnings: tuple[str, ...] = ()


def bootstrap_interval(
    values: Sequence[float],
    *,
    statistic: Callable[[np.ndarray], float] = np.mean,
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 0,
    block_ids: Sequence[str | int] | None = None,
) -> ConfidenceInterval:
    if not 0 < confidence_level < 1 or not math.isfinite(confidence_level):
        raise ValueError("confidence_level must be between zero and one")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    arr = np.asarray(values, dtype=np.float64)
    if arr.ndim != 1 or arr.size == 0 or not np.isfinite(arr).all():
        raise ValueError("values must be a non-empty finite 1D sequence")
    rng = np.random.default_rng(seed)
    warnings: list[str] = []
    if block_ids is None:
        reps = arr[rng.integers(0, arr.size, size=(resamples, arr.size))]
        estimates = np.asarray([statistic(row) for row in reps], dtype=np.float64)
        method = "seeded percentile bootstrap"
    else:
        if len(block_ids) != arr.size:
            raise ValueError("block_ids must align with values")
        labels: list[str | int] = list(dict.fromkeys(block_ids))
        blocks = [
            np.flatnonzero(np.asarray(block_ids, dtype=object) == label)
            for label in labels
        ]
        if len(blocks) < 2:
            warnings.append("fewer than two independent blocks; interval is unreliable")
        indices = rng.integers(0, len(blocks), size=(resamples, len(blocks)))
        if all(len(block) == len(blocks[0]) for block in blocks):
            reps = np.stack(
                [arr[np.concatenate([blocks[i] for i in row])] for row in indices]
            )
            estimates = np.asarray([statistic(row) for row in reps], dtype=np.float64)
        else:
            estimates = np.asarray(
                [
                    statistic(arr[np.concatenate([blocks[i] for i in row])])
                    for row in indices
                ],
                dtype=np.float64,
            )
        method = "seeded percentile block bootstrap"
    alpha = (1 - confidence_level) / 2
    lower, upper = np.quantile(estimates, [alpha, 1 - alpha], method="linear")
    return ConfidenceInterval(
        float(statistic(arr)),
        float(lower),
        float(upper),
        confidence_level,
        method,
        resamples,
        tuple(warnings),
    )
