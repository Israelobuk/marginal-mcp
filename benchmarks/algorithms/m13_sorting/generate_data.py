"""Generate independent int64 sorting optimization and holdout cases."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SIZES = (32, 4_096, 65_536)
INT64_MIN = -(1 << 63)
INT64_MAX = (1 << 63) - 1


def _split(seed: int, prefix: str) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    cases: list[dict[str, Any]] = []
    for size in SIZES:
        random_values = [rng.randint(INT64_MIN, INT64_MAX) for _ in range(size)]
        duplicate_values = [rng.randint(-16, 16) for _ in range(size)]
        ordered_values = sorted(rng.randint(-1_000_000, 1_000_000) for _ in range(size))
        boundary_values = [INT64_MIN, INT64_MAX, -1, 0, 1] * (size // 5)
        boundary_values.extend([INT64_MIN, INT64_MAX, -1, 0, 1][: size % 5])
        values_by_family = {
            "random-int64": random_values,
            "duplicates": duplicate_values,
            "already-sorted": ordered_values,
            "reverse-sorted": list(reversed(ordered_values)),
            "int64-boundaries": boundary_values,
        }
        for family, values in values_by_family.items():
            cases.append(
                {
                    "id": f"{prefix}-{family}-n{size}",
                    "input": values,
                    "expected": sorted(values),
                    "work_units": size,
                }
            )
    return cases


def main() -> None:
    seeds = {
        "optimization": (20261213, 20261215),
        "holdout": (20261214, 20261216),
    }
    for name, (seed, rust_seed) in seeds.items():
        original = _split(seed, name)
        payload = json.dumps(original, separators=(",", ":"), allow_nan=False)
        (ROOT / f"{name}.json").write_bytes((payload + "\n").encode("utf-8"))
        expanded = original + _split(rust_seed, f"{name}-independent")
        expanded_payload = json.dumps(expanded, separators=(",", ":"), allow_nan=False)
        (ROOT / f"{name}-rust.json").write_bytes(
            (expanded_payload + "\n").encode("utf-8")
        )


if __name__ == "__main__":
    main()
