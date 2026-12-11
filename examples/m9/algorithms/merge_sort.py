"""Merge-sort candidate for the M9 local algorithm workload."""

from __future__ import annotations


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("this candidate accepts no configuration")


def _merge_sort(values: list[int]) -> list[int]:
    if len(values) < 2:
        return list(values)
    middle = len(values) // 2
    left = _merge_sort(values[:middle])
    right = _merge_sort(values[middle:])
    merged: list[int] = []
    left_index = right_index = 0
    while left_index < len(left) and right_index < len(right):
        if left[left_index] <= right[right_index]:
            merged.append(left[left_index])
            left_index += 1
        else:
            merged.append(right[right_index])
            right_index += 1
    return merged + left[left_index:] + right[right_index:]


def execute(state: None, values: list[int]) -> list[int]:
    return _merge_sort(values)


def teardown(state: None) -> None:
    pass
