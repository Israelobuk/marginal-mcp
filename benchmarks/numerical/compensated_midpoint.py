"""Scalar midpoint quadrature with accurate compensated summation."""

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
    samples = (math.sin(a + (index + 0.5) * step) for index in range(n))
    return math.fsum(samples) * step


def teardown(state: None) -> None:
    pass
