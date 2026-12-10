import numpy as np


def setup(config: dict[str, object]) -> None:
    return None


def execute(state: None, values: list[int]) -> list[int]:
    return np.sort(np.asarray(values, dtype=np.int64)).tolist()


def teardown(state: None) -> None:
    pass
