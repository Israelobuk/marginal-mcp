"""Fixed float64 logistic-regression inference reference."""

from __future__ import annotations

import math
from typing import Any

WEIGHTS = (0.75, -1.1, 0.4, 0.95, -0.6, 0.2)
BIAS = -0.15


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("reference candidate accepts no runtime configuration")


def predict_scores(rows: list[list[float]]) -> list[float]:
    scores: list[float] = []
    for row in rows:
        if len(row) != len(WEIGHTS):
            raise ValueError("feature width does not match the fixed model")
        linear = BIAS + sum(
            weight * value for weight, value in zip(WEIGHTS, row, strict=True)
        )
        scores.append(1.0 / (1.0 + math.exp(-linear)))
    return scores


def execute(state: None, value: dict[str, Any]) -> dict[str, list[int]]:
    rows = value["features"]
    return {"predictions": [int(score >= 0.5) for score in predict_scores(rows)]}


def teardown(state: None) -> None:
    pass
