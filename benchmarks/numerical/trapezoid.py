"""Composite trapezoid-rule alternative."""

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
    interior = math.fsum(math.sin(a + index * step) for index in range(1, n))
    return step * (0.5 * math.sin(a) + interior + 0.5 * math.sin(b))


def teardown(state: None) -> None:
    pass
