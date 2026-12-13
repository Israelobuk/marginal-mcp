"""Generate deterministic optimization and independent holdout cases."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _cases(seed: int, sizes: tuple[int, ...], count: int) -> list[dict[str, object]]:
    rng = random.Random(seed)
    rows: list[dict[str, object]] = []
    for index in range(count):
        a = rng.uniform(-2.0, 2.0)
        width = rng.uniform(0.25, 3.0)
        b = a + width
        n = sizes[index % len(sizes)]
        rows.append(
            {
                "id": f"seed-{seed}-n{n}-case-{index}",
                "input": {"a": a, "b": b, "n": n},
                "expected": math.cos(a) - math.cos(b),
                "work_units": n,
            }
        )
    return rows


def main() -> None:
    splits = {
        "optimization.json": _cases(20261212, (256, 4096, 32768), 18),
        "holdout.json": _cases(20261213, (1024, 8192, 65536), 18),
    }
    for name, rows in splits.items():
        (ROOT / name).write_text(
            json.dumps(rows, separators=(",", ":"), allow_nan=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )


if __name__ == "__main__":
    main()
