"""Scalar midpoint quadrature baseline."""

from __future__ import annotations

import math


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def execute(state: None, case: dict[str, float | int]) -> float:
    a = float(case["a"])
    b = float(case["b"])
    n = int(case["n"])
    step = (b - a) / n
    total = 0.0
    for index in range(n):
        total += math.sin(a + (index + 0.5) * step)
    return total * step


def teardown(state: None) -> None:
    pass
