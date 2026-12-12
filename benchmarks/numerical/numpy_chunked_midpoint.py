"""Chunked NumPy midpoint quadrature with bounded temporary arrays."""

from __future__ import annotations

import numpy as np


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def execute(state: None, case: dict[str, float | int]) -> float:
    a = float(case["a"])
    b = float(case["b"])
    n = int(case["n"])
    step = (b - a) / n
    chunk = 8192
    total = 0.0
    for start in range(0, n, chunk):
        stop = min(start + chunk, n)
        indices = np.arange(start, stop, dtype=np.float64)
        total += float(np.sin(a + (indices + 0.5) * step).sum(dtype=np.float64))
    return total * step


def teardown(state: None) -> None:
    pass
