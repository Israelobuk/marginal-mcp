def setup(config: dict[str, object]) -> None:
    return None


def execute(state: None, values: list[int]) -> list[int]:
    if len(values) <= 1:
        return list(values)
    middle = len(values) // 2
    left, right = execute(state, values[:middle]), execute(state, values[middle:])
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i] <= right[j]:
            result.append(left[i])
            i += 1
        else:
            result.append(right[j])
            j += 1
    return result + left[i:] + right[j:]


def teardown(state: None) -> None:
    pass
