"""Bounded thread-pool alternatives for independent shard aggregation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any


def _score_group(group: list[list[int]]) -> list[int]:
    return [sum(value * value + value % 7 for value in shard) for shard in group]


@dataclass(slots=True)
class PoolState:
    executor: ThreadPoolExecutor
    batch_size: int


def setup(config: dict[str, Any]) -> PoolState:
    if set(config) - {"workers", "batch_size"}:
        raise ValueError("unsupported thread-pool configuration")
    workers = config.get("workers", 2)
    batch_size = config.get("batch_size", 1)
    if type(workers) is not int or workers not in {2, 4, 8}:
        raise ValueError("workers must be one of 2, 4, or 8")
    if type(batch_size) is not int or batch_size not in {1, 4, 8}:
        raise ValueError("batch_size must be one of 1, 4, or 8")
    return PoolState(ThreadPoolExecutor(max_workers=workers), batch_size)


def execute(state: PoolState, value: dict[str, list[list[int]]]) -> list[int]:
    """Map shard batches while preserving input order and exact results."""
    shards = value["shards"]
    batch_size = state.batch_size
    groups = [
        shards[index : index + batch_size]
        for index in range(0, len(shards), batch_size)
    ]
    grouped_results = state.executor.map(_score_group, groups)
    return [value for group in grouped_results for value in group]


def teardown(state: PoolState) -> None:
    state.executor.shutdown(wait=True, cancel_futures=True)
