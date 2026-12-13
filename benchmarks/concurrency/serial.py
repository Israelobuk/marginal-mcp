"""Serial reference for independent integer shard aggregation."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("serial baseline accepts no configuration")


def _score(shard: list[int]) -> int:
    return sum(value * value + value % 7 for value in shard)


def execute(state: None, value: dict[str, list[list[int]]]) -> list[int]:
    shards = value["shards"]
    return [_score(shard) for shard in shards]


def teardown(state: None) -> None:
    pass
