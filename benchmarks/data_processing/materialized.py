"""Baseline JSONL-style batch pipeline with materialized intermediate rows."""

from __future__ import annotations

import json
from typing import Any


def setup(config: dict[str, object]) -> None:
    if config:
        raise ValueError("materialized accepts no configuration")


def execute(state: None, case: dict[str, Any]) -> dict[str, Any]:
    parsed = [json.loads(line) for line in case["rows"]]
    selected = [
        row
        for row in parsed
        if row["region"] == case["region"]
        and case["start_date"] <= row["date"] <= case["end_date"]
    ]
    return {
        "count": len(selected),
        "total_cents": sum(row["cents"] for row in selected),
        "daily_cents": {
            date: sum(row["cents"] for row in selected if row["date"] == date)
            for date in sorted({row["date"] for row in selected})
        },
    }


def teardown(state: None) -> None:
    pass
