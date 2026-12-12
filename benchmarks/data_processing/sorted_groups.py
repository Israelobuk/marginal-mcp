"""Filter and sort qualifying events before adjacent region aggregation."""

from __future__ import annotations

import json
from itertools import groupby
from typing import Any


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("sorted_groups accepts no configuration")


def execute(state: None, case: dict[str, Any]) -> dict[str, Any]:
    region = case["region"]
    start_date = case["start_date"]
    end_date = case["end_date"]
    selected = [
        row
        for row in (json.loads(line) for line in case["rows"])
        if row["region"] == region and start_date <= row["date"] <= end_date
    ]
    selected.sort(key=lambda row: row["date"])
    count = 0
    total_cents = 0
    daily_cents: dict[str, int] = {}
    for date, group in groupby(selected, key=lambda row: row["date"]):
        day_total = 0
        for row in group:
            count += 1
            total_cents += row["cents"]
            day_total += row["cents"]
        daily_cents[date] = day_total
    return {
        "count": count,
        "total_cents": total_cents,
        "daily_cents": daily_cents,
    }


def teardown(state: None) -> None:
    pass
