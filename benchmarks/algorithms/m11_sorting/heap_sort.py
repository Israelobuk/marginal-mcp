"""Heap-sort alternative using Python's heapq primitives."""

from __future__ import annotations

import heapq


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("heap sort accepts no configuration")


def execute(state: None, values: list[int]) -> list[int]:
    heap = list(values)
    heapq.heapify(heap)
    return [heapq.heappop(heap) for _ in range(len(heap))]


def teardown(state: None) -> None:
    pass
