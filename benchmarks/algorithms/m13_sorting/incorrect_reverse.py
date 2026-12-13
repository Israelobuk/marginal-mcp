"""Incorrect descending-order negative control for exact correctness checks."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("incorrect control accepts no configuration")


def execute(state: None, values: list[int]) -> list[int]:
    return sorted(values, reverse=True)


def teardown(state: None) -> None:
    pass
