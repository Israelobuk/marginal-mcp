"""Scalar float32 inference candidate for a fixed logistic model."""

from __future__ import annotations

import struct
from typing import Any

WEIGHTS = (0.75, -1.1, 0.4, 0.95, -0.6, 0.2)
BIAS = -0.15


def _float32(value: float) -> float:
    return struct.unpack("!f", struct.pack("!f", value))[0]


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("float32 scalar candidate accepts no runtime configuration")


def execute(state: None, value: dict[str, Any]) -> list[int]:
    output: list[int] = []
    for row in value["features"]:
        if len(row) != len(WEIGHTS):
            raise ValueError("feature width does not match the fixed model")
        linear = _float32(BIAS)
        for weight, feature in zip(WEIGHTS, row, strict=True):
            product = _float32(_float32(weight) * _float32(float(feature)))
            linear = _float32(linear + product)
        output.append(int(linear >= 0.0))
    return output


def teardown(state: None) -> None:
    pass
