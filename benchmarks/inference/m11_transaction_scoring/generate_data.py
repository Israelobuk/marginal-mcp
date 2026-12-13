"""Generate seeded batch-inference optimization and holdout cases."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
WEIGHTS = (0.75, -1.1, 0.4, 0.95, -0.6, 0.2)
BIAS = -0.15
BATCH_SIZES = (1, 16, 128, 512)
SEEDS = {"optimization": 20261212, "holdout": 20261213}


def _predict(row: list[float]) -> int:
    linear = BIAS + sum(
        weight * feature for weight, feature in zip(WEIGHTS, row, strict=True)
    )
    return int(linear >= 0.0)


def _case(
    rng: random.Random, split: str, batch_size: int, index: int
) -> dict[str, Any]:
    features = [[rng.uniform(-2.0, 2.0) for _ in WEIGHTS] for _ in range(batch_size)]
    predictions = [_predict(row) for row in features]
    # Add fixed synthetic label noise so accuracy remains a distinct quality
    # measure from exact numerical reference-prediction equivalence.
    labels = [
        prediction if rng.random() >= 0.08 else 1 - prediction
        for prediction in predictions
    ]
    return {
        "id": f"{split}-batch-{batch_size}-{index}",
        "input": {"features": features},
        "expected": labels,
        "work_units": batch_size,
    }


def _split(seed: int, split: str) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    return [
        _case(rng, split, batch_size, index)
        for batch_size in BATCH_SIZES
        for index in range(3)
    ]


def main() -> None:
    for split, seed in SEEDS.items():
        payload = json.dumps(
            _split(seed, split), separators=(",", ":"), allow_nan=False
        )
        (ROOT / f"{split}.json").write_bytes((payload + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
