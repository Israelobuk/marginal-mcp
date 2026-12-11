"""Built-in sort candidate for the M9 local algorithm workload."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def execute(state: None, values: list[int]) -> list[int]:
    return sorted(values)


def teardown(state: None) -> None:
    pass
