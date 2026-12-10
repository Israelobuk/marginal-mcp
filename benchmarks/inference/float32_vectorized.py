"""Vectorized float32 logistic-regression inference candidate."""

from __future__ import annotations

from typing import Any

import numpy as np

WEIGHTS = np.asarray((0.75, -1.1, 0.4, 0.95, -0.6, 0.2), dtype=np.float32)
BIAS = np.float32(-0.15)


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("float32 candidate accepts no runtime configuration")


def predict_scores(rows: list[list[float]]) -> list[float]:
    values = np.asarray(rows, dtype=np.float32)
    if values.ndim != 2 or values.shape[1] != WEIGHTS.shape[0]:
        raise ValueError("feature matrix does not match the fixed model")
    linear = values @ WEIGHTS + BIAS
    scores = 1.0 / (1.0 + np.exp(-linear))
    return [float(value) for value in scores]


def execute(state: None, value: dict[str, Any]) -> dict[str, list[int]]:
    rows = value["features"]
    return {"predictions": [int(score >= 0.5) for score in predict_scores(rows)]}


def teardown(state: None) -> None:
    pass
