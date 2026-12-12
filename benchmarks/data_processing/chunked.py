"""Batch partial aggregation with bounded intermediate state."""

from __future__ import annotations

import json
from typing import Any

CHUNK_SIZE = 256


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("chunked accepts no configuration")


def execute(state: None, case: dict[str, Any]) -> dict[str, Any]:
    count = 0
    total_cents = 0
    daily_cents: dict[str, int] = {}
    rows = case["rows"]
    for offset in range(0, len(rows), CHUNK_SIZE):
        partial_count = 0
        partial_total = 0
        partial_daily: dict[str, int] = {}
        for line in rows[offset : offset + CHUNK_SIZE]:
            row = json.loads(line)
            if (
                row["region"] == case["region"]
                and case["start_date"] <= row["date"] <= case["end_date"]
            ):
                partial_count += 1
                partial_total += row["cents"]
                date = row["date"]
                partial_daily[date] = partial_daily.get(date, 0) + row["cents"]
        count += partial_count
        total_cents += partial_total
        for date, cents in partial_daily.items():
            daily_cents[date] = daily_cents.get(date, 0) + cents
    return {
        "count": count,
        "total_cents": total_cents,
        "daily_cents": daily_cents,
    }


def teardown(state: None) -> None:
    pass
