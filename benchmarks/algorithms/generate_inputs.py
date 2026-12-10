"""Reproduce the two signed workload inputs from their independent seeds."""

import json
import random
from pathlib import Path

from reference import expected


def generate(split: str, seed: int) -> None:
    rng = random.Random(seed)
    inputs = [[], [1], [3, -2, 3, 0]]
    inputs.extend(
        [rng.randint(-100, 100) for _ in range(n)] for n in (8, 16, 64, 256, 512)
    )
    records = [
        {"id": f"{split}-{i}", "input": value, "expected": expected(value)}
        for i, value in enumerate(inputs)
    ]
    Path(__file__).with_name(f"{split}.json").write_bytes(
        (json.dumps(records, separators=(",", ":")) + "\n").encode()
    )


if __name__ == "__main__":
    generate("optimization", 42)
    generate("holdout", 947)
