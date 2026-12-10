"""Generate the pinned synthetic inference evaluation splits deterministically."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

WEIGHTS = (0.75, -1.1, 0.4, 0.95, -0.6, 0.2)
BIAS = -0.15
SEED = 20261210
BATCH_SIZES = (1, 4, 16)
ROWS_PER_BATCH_SIZE = 4


def _score(row: list[float]) -> float:
    linear = BIAS + sum(
        weight * value for weight, value in zip(WEIGHTS, row, strict=True)
    )
    return 1.0 / (1.0 + math.exp(-linear))


def build_split(seed: int, prefix: str) -> list[dict[str, object]]:
    rng = random.Random(seed)
    records: list[dict[str, object]] = []
    for batch_size in BATCH_SIZES:
        for batch_index in range(ROWS_PER_BATCH_SIZE):
            features = [
                [rng.uniform(-2.0, 2.0) for _ in WEIGHTS] for _ in range(batch_size)
            ]
            # The generator is the independent label oracle. Bernoulli outcomes
            # add realistic irreducible noise to this small fixed model task.
            scores = [_score(row) for row in features]
            labels = [int(rng.random() < score) for score in scores]
            predictions = [int(score >= 0.5) for score in scores]
            records.append(
                {
                    "id": f"{prefix}-batch-{batch_size}-{batch_index}",
                    "input": {"features": features, "labels": labels},
                    "expected": {"predictions": predictions},
                }
            )
    return records


def write_splits(directory: Path | None = None) -> None:
    root = directory or Path(__file__).resolve().parent
    (root / "optimization.json").write_text(
        json.dumps(build_split(SEED, "optimization"), separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    (root / "holdout.json").write_text(
        json.dumps(build_split(SEED + 1, "holdout"), separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    write_splits()
