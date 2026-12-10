def setup(config: dict[str, object]) -> None:
    return None


def execute(state: None, values: list[int]) -> list[int]:
    return sorted(values)


def teardown(state: None) -> None:
    pass
