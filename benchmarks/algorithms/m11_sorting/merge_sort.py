"""Recursive merge-sort alternative."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("merge sort accepts no configuration")


def _merge(values: list[int]) -> list[int]:
    if len(values) < 2:
        return list(values)
    middle = len(values) // 2
    left = _merge(values[:middle])
    right = _merge(values[middle:])
    result: list[int] = []
    left_index = right_index = 0
    while left_index < len(left) and right_index < len(right):
        if left[left_index] <= right[right_index]:
            result.append(left[left_index])
            left_index += 1
        else:
            result.append(right[right_index])
            right_index += 1
    return result + left[left_index:] + right[right_index:]


def execute(state: None, values: list[int]) -> list[int]:
    return _merge(values)


def teardown(state: None) -> None:
    pass
