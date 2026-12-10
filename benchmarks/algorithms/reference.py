"""Independent counting oracle for this bounded integer workload."""

from collections import Counter


def expected(values: list[int]) -> list[int]:
    counts = Counter(values)
    return [x for x in range(-100, 101) for _ in range(counts[x])]
