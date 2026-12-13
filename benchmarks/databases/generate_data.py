"""Generate deterministic optimization and holdout SQLite query cases."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SIZES = (1_000, 5_000, 20_000)
REGIONS = ("north", "south", "east", "west")


def _case(seed: int, size: int, query_region: str) -> dict[str, Any]:
    rng = random.Random(seed)
    rows: list[list[str | int]] = []
    count = 0
    total = 0
    for _ in range(size):
        region = rng.choice(REGIONS)
        amount = rng.randint(1, 250_000)
        rows.append([region, amount])
        if region == query_region:
            count += 1
            total += amount
    return {
        "id": f"n{size}-{query_region}",
        "input": {"rows": rows, "query_region": query_region},
        "expected": {"count": count, "total": total},
        "work_units": size,
    }


def _split(seed: int) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for size in SIZES:
        for offset, region in enumerate(("north", "south")):
            cases.append(_case(seed + size * 13 + offset * 7_919, size, region))
    return cases


def main() -> None:
    for name, seed in (("optimization", 20261212), ("holdout", 20261213)):
        payload = json.dumps(_split(seed), separators=(",", ":"), allow_nan=False)
        (ROOT / f"{name}.json").write_bytes((payload + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
