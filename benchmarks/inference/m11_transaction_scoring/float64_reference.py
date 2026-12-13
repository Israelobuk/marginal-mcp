"""Scalar float64 logistic-regression inference baseline."""

from __future__ import annotations

import math
from typing import Any

WEIGHTS = (0.75, -1.1, 0.4, 0.95, -0.6, 0.2)
BIAS = -0.15


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("baseline accepts no runtime configuration")


def execute(state: None, value: dict[str, Any]) -> list[int]:
    output: list[int] = []
    for row in value["features"]:
        if len(row) != len(WEIGHTS):
            raise ValueError("feature width does not match the fixed model")
        linear = BIAS + sum(
            weight * feature for weight, feature in zip(WEIGHTS, row, strict=True)
        )
        score = 1.0 / (1.0 + math.exp(-linear))
        output.append(int(score >= 0.5))
    return output


def teardown(state: None) -> None:
    pass
