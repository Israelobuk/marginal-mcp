import heapq


def setup(config: dict[str, object]) -> None:
    return None


def execute(state: None, values: list[int]) -> list[int]:
    heap = list(values)
    heapq.heapify(heap)
    return [heapq.heappop(heap) for _ in range(len(heap))]


def teardown(state: None) -> None:
    pass
