"""Generate seeded sorting optimization and holdout cases at three sizes."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SIZES = (256, 8_192, 65_536)


def _split(seed: int, prefix: str) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    cases: list[dict[str, Any]] = []
    for size in SIZES:
        for family in ("random", "duplicates"):
            if family == "random":
                values = [rng.randint(-1_000_000, 1_000_000) for _ in range(size)]
            else:
                values = [rng.randint(-32, 32) for _ in range(size)]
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
    for name, seed in (("optimization", 20261212), ("holdout", 20261213)):
        payload = json.dumps(_split(seed, name), separators=(",", ":"), allow_nan=False)
        (ROOT / f"{name}.json").write_bytes((payload + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
