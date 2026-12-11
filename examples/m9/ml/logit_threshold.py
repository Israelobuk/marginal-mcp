"""Equivalent binary logistic prediction using the zero-logit threshold."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def execute(state: None, features: list[float]) -> int:
    if len(features) != 2:
        raise ValueError("expected exactly two features")
    logit = 1.25 * features[0] - 0.75 * features[1] + 0.1
    return int(logit >= 0.0)


def teardown(state: None) -> None:
    pass
