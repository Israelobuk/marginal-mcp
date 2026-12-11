"""Logistic probability prediction reference pipeline."""

from __future__ import annotations

import math


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def execute(state: None, features: list[float]) -> int:
    if len(features) != 2:
        raise ValueError("expected exactly two features")
    logit = 1.25 * features[0] - 0.75 * features[1] + 0.1
    probability = 1.0 / (1.0 + math.exp(-logit))
    return int(probability >= 0.5)


def teardown(state: None) -> None:
    pass
