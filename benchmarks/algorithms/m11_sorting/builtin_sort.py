"""Built-in stable sort baseline."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("built-in sort accepts no configuration")


def execute(state: None, values: list[int]) -> list[int]:
    return sorted(values)


def teardown(state: None) -> None:
    pass
