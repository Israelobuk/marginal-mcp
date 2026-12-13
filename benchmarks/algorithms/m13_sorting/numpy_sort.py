"""NumPy int64 sorting candidate, including list-to-array conversion."""

from __future__ import annotations

import numpy as np


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("NumPy sort accepts no configuration")


def execute(state: None, values: list[int]) -> list[int]:
    return np.sort(np.asarray(values, dtype=np.int64)).tolist()


def teardown(state: None) -> None:
    pass
