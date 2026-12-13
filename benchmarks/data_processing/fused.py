"""Single-pass JSONL parsing, filtering, and aggregation pipeline."""

from __future__ import annotations

import json
from typing import Any


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("fused accepts no configuration")


def execute(state: None, case: dict[str, Any]) -> dict[str, Any]:
    count = 0
    total_cents = 0
    daily_cents: dict[str, int] = {}
    region = case["region"]
    start_date = case["start_date"]
    end_date = case["end_date"]
    for line in case["rows"]:
        row = json.loads(line)
        if row["region"] == region and start_date <= row["date"] <= end_date:
            count += 1
            total_cents += row["cents"]
            date = row["date"]
            daily_cents[date] = daily_cents.get(date, 0) + row["cents"]
    return {
        "count": count,
        "total_cents": total_cents,
        "daily_cents": daily_cents,
    }


def teardown(state: None) -> None:
    pass
