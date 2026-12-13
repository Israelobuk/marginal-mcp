"""Generate deterministic optimization and holdout transaction event batches."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
SIZES = (512, 2048, 8192)
QUERIES = (
    ("north", "2026-01-04", "2026-01-19"),
    ("south", "2026-01-13", "2026-01-27"),
)
REGIONS = ("north", "south", "east", "west")
SEEDS = {"optimization": 20261212, "holdout": 991712}


def _case(seed: int, size: int, region: str, start: str, end: str) -> dict[str, Any]:
    randomizer = random.Random(seed)
    rows: list[str] = []
    count = 0
    total_cents = 0
    daily_cents: dict[str, int] = {}
    for index in range(size):
        day = randomizer.randint(1, 31)
        date = f"2026-01-{day:02d}"
        row_region = randomizer.choice(REGIONS)
        cents = randomizer.randint(1, 250_000)
        row = {
            "event_id": f"evt-{seed}-{index}",
            "region": row_region,
            "date": date,
            "cents": cents,
            "kind": "debit" if index % 3 else "credit",
        }
        rows.append(json.dumps(row, separators=(",", ":"), sort_keys=True))
        if row_region == region and start <= date <= end:
            count += 1
            total_cents += cents
            daily_cents[date] = daily_cents.get(date, 0) + cents
    return {
        "id": f"n{size}-{region}",
        "input": {
            "size": size,
            "region": region,
            "start_date": start,
            "end_date": end,
            "rows": rows,
        },
        "expected": {
            "count": count,
            "total_cents": total_cents,
            "daily_cents": daily_cents,
        },
        "work_units": size,
    }


def generate_split(split: str, seed: int) -> list[dict[str, Any]]:
    cases = []
    index = 0
    for size in SIZES:
        for region, start, end in QUERIES:
            case_seed = seed + index * 104_729 + size * 17
            cases.append(_case(case_seed, size, region, start, end))
            index += 1
    return cases


def main() -> None:
    for split, seed in SEEDS.items():
        path = ROOT / f"{split}.json"
        payload = json.dumps(
            generate_split(split, seed), ensure_ascii=False, separators=(",", ":")
        )
        encoded = (payload + "\n").encode("utf-8")
        if len(encoded) > MAX_ARTIFACT_BYTES:
            raise SystemExit(f"{path.name} exceeds the 64 MiB artifact limit")
        path.write_bytes(encoded)
        print(f"{path.name}: {len(encoded):,} bytes; seed={seed}; cases=6")


if __name__ == "__main__":
    main()
