"""Vectorized float32 logistic-regression inference candidate."""

from __future__ import annotations

from typing import Any

import numpy as np

WEIGHTS = np.asarray((0.75, -1.1, 0.4, 0.95, -0.6, 0.2), dtype=np.float32)
BIAS = np.float32(-0.15)


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("float32 candidate accepts no runtime configuration")


def execute(state: None, value: dict[str, Any]) -> list[int]:
    features = np.asarray(value["features"], dtype=np.float32)
    if features.ndim != 2 or features.shape[1] != WEIGHTS.shape[0]:
        raise ValueError("feature matrix does not match the fixed model")
    logits = features @ WEIGHTS + BIAS
    return [int(logit >= 0.0) for logit in logits]


def teardown(state: None) -> None:
    pass
