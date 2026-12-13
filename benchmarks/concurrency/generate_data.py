"""Generate deterministic optimization and holdout shard workloads."""

from __future__ import annotations

import json
import random
from pathlib import Path

SIZES = ((8, 512), (16, 2048), (32, 4096), (64, 4096))


def _score(shard: list[int]) -> int:
    return sum(value * value + value % 7 for value in shard)


def _cases(seed: int) -> list[dict[str, object]]:
    rng = random.Random(seed)
    output: list[dict[str, object]] = []
    for size_index, (shard_count, values_per_shard) in enumerate(SIZES):
        shards = [
            [rng.randrange(-1_000_000, 1_000_001) for _ in range(values_per_shard)]
            for _ in range(shard_count)
        ]
        output.append(
            {
                "id": f"size-{size_index + 1}",
                "input": {"shards": shards},
                "expected": [_score(shard) for shard in shards],
                "work_units": shard_count * values_per_shard,
            }
        )
    return output


def main() -> None:
    root = Path(__file__).resolve().parent
    for filename, seed in (("optimization.json", 11721), ("holdout.json", 11722)):
        payload = json.dumps(_cases(seed), separators=(",", ":")) + "\n"
        (root / filename).write_text(payload, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
